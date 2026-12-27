# multi-bus-gateway-esphome — the ESP firmware life for the Multi-Bus Gateway.
# Copyright (C) 2026 Stefan Maldaianu <stefan@multibus.dev>  — AGPL-3.0-or-later
"""A UART on a TCP port, byte for byte: the node is a transparent RS485-to-network
converter, read by the gateway as a bridge of kind `rtu_transparent`.

One client at a time; a new one takes the line over (a connection left
half-open by a Wi-Fi drop must never lock the gateway out). Bytes from the bus
are sent once the line has been quiet for 3.5 characters, so an RTU frame
travels whole. No authentication: Modbus RTU has none (docs/security.md).

The line has one owner at a time. A client's request owns it until its answer
is delivered, or for `client_timeout` (set it to at least the client's own
timeout: MBG's is 3 s by default). An answer later than that, or one to a client
that left or was taken over, is dropped whole: it never reaches the next owner.

Transactions (`command(json)`, from MQTT): one request on the bus and its
answer, raw (`hex`) or Modbus (`modbus: {unit, fc, address, count|value|values}`,
the CRC made and checked here). They take turns with the TCP client: a
transaction starts only when the line is idle, and the client's bytes wait
while it runs. `transactions`: NONE, READ (Modbus functions 1–4 only),
READ_WRITE. The answer goes to `on_reply` as JSON.
"""
from esphome import automation
import esphome.codegen as cg
from esphome.components import socket, uart
import esphome.config_validation as cv
from esphome.const import CONF_ID, CONF_PORT, CONF_TRIGGER_ID

CODEOWNERS = ["@sm26449"]
DEPENDENCIES = ["uart", "network"]
AUTO_LOAD = ["socket", "json"]
MULTI_CONF = True

CONF_BUFFER_SIZE = "buffer_size"
CONF_TRANSACTIONS = "transactions"
CONF_ON_REPLY = "on_reply"
CONF_CLIENT_TIMEOUT = "client_timeout"

ns = cg.esphome_ns.namespace("mbg_serial_bridge")
SerialBridge = ns.class_("SerialBridge", cg.Component, uart.UARTDevice)
ReplyTrigger = ns.class_("ReplyTrigger", automation.Trigger.template(cg.std_string))
Access = ns.enum("Access")
ACCESS = {"NONE": Access.ACCESS_NONE, "READ": Access.ACCESS_READ, "READ_WRITE": Access.ACCESS_READ_WRITE}


def _sockets(config):
    if config[CONF_PORT]:
        # the client, and a second one for the moment a newcomer takes over
        socket.consume_sockets(2, "mbg_serial_bridge")(config)
        socket.consume_sockets(1, "mbg_serial_bridge", socket.SocketType.TCP_LISTEN)(config)
    return config


CONFIG_SCHEMA = cv.All(
    cv.Schema(
        {
            cv.GenerateID(): cv.declare_id(SerialBridge),
            # 0: no TCP port (MQTT transactions only)
            cv.Optional(CONF_PORT, default=4196): cv.Any(cv.one_of(0, int=True), cv.port),
            cv.Optional(CONF_BUFFER_SIZE, default=512): cv.int_range(min=64, max=4096),
            cv.Optional(CONF_TRANSACTIONS, default="NONE"): cv.enum(ACCESS, upper=True),
            cv.Optional(CONF_CLIENT_TIMEOUT, default="3s"): cv.All(
                cv.positive_time_period_milliseconds,
                cv.Range(min=cv.TimePeriod(milliseconds=100), max=cv.TimePeriod(seconds=10)),
            ),
            cv.Optional(CONF_ON_REPLY): automation.validate_automation(
                {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(ReplyTrigger)}
            ),
        }
    )
    .extend(cv.COMPONENT_SCHEMA)
    .extend(uart.UART_DEVICE_SCHEMA),
    _sockets,
)


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    await uart.register_uart_device(var, config)
    cg.add(var.set_port(config[CONF_PORT]))
    cg.add(var.set_buffer_size(config[CONF_BUFFER_SIZE]))
    cg.add(var.set_access(config[CONF_TRANSACTIONS]))
    cg.add(var.set_client_timeout(config[CONF_CLIENT_TIMEOUT].total_milliseconds))
    for conf in config.get(CONF_ON_REPLY, []):
        trigger = cg.new_Pvariable(conf[CONF_TRIGGER_ID], var)
        await automation.build_automation(trigger, [(cg.std_string, "x")], conf)
