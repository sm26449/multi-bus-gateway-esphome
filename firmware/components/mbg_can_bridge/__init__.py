# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""A CAN bus on a TCP port as SLCAN (the Lawicel ASCII protocol that python-can,
SavvyCAN and slcand speak): the gateway, or any CAN tool, sees every frame and
may send its own.

Sending is off unless `allow_tx`; with it off the controller is also put in
listen-only mode by the configuration (it cannot transmit, not even an ACK).
`tx_ids` limits what may be sent, from TCP and from MQTT alike. One TCP client
at a time; a new one takes the line over. Frames the client cannot take fast
enough are dropped and counted, never queued without bound.

`command(json)` sends one frame from MQTT ({"ref", "id", "ext", "rtr", "data"});
the outcome goes to `on_result` as JSON.
"""
from esphome import automation
import esphome.codegen as cg
from esphome.components import canbus, socket
import esphome.config_validation as cv
from esphome.const import CONF_ID, CONF_PORT, CONF_TRIGGER_ID

CODEOWNERS = ["@sm26449"]
DEPENDENCIES = ["network"]
AUTO_LOAD = ["socket", "json"]
MULTI_CONF = True

CONF_CANBUS_ID = "canbus_id"
CONF_ALLOW_TX = "allow_tx"
CONF_TX_IDS = "tx_ids"
CONF_BUFFER_SIZE = "buffer_size"
CONF_ON_RESULT = "on_result"

ns = cg.esphome_ns.namespace("mbg_can_bridge")
CanBridge = ns.class_("CanBridge", cg.Component)
ResultTrigger = ns.class_("ResultTrigger", automation.Trigger.template(cg.std_string))


def _sockets(config):
    if config[CONF_PORT]:
        socket.consume_sockets(2, "mbg_can_bridge")(config)
        socket.consume_sockets(1, "mbg_can_bridge", socket.SocketType.TCP_LISTEN)(config)
    return config


CONFIG_SCHEMA = cv.All(
    cv.Schema(
        {
            cv.GenerateID(): cv.declare_id(CanBridge),
            cv.Required(CONF_CANBUS_ID): cv.use_id(canbus.CanbusComponent),
            # 0: no TCP port (local decoding and MQTT only)
            cv.Optional(CONF_PORT, default=4296): cv.Any(cv.one_of(0, int=True), cv.port),
            cv.Optional(CONF_ALLOW_TX, default=False): cv.boolean,
            cv.Optional(CONF_TX_IDS, default=[]): cv.ensure_list(cv.int_range(min=0, max=0x1FFFFFFF)),
            cv.Optional(CONF_BUFFER_SIZE, default=4096): cv.int_range(min=256, max=32768),
            cv.Optional(CONF_ON_RESULT): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(ResultTrigger)}
            ),
        }
    ).extend(cv.COMPONENT_SCHEMA),
    _sockets,
)


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    bus = await cg.get_variable(config[CONF_CANBUS_ID])
    cg.add(var.set_canbus(bus))
    cg.add(var.set_port(config[CONF_PORT]))
    cg.add(var.set_allow_tx(config[CONF_ALLOW_TX]))
    for i in config[CONF_TX_IDS]:
        cg.add(var.add_tx_id(i))
    cg.add(var.set_buffer_size(config[CONF_BUFFER_SIZE]))
    for conf in config.get(CONF_ON_RESULT, []):
        trigger = cg.new_Pvariable(conf[CONF_TRIGGER_ID], var)
        await automation.build_automation(trigger, [(cg.std_string, "x")], conf)
