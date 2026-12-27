# MQTT stand-in for ESPHome's host platform (whose mqtt component does not run
# there), for the tests only: "topic<TAB>json" lines over a pseudo-terminal.
# Incoming lines run the generated on_json_message handlers (the same actions,
# moved here by tests/firmware/host_config.py); publish() writes a line back.
# "!connect" and "!disconnect" are the broker coming and going: they run the
# generated on_connect and on_disconnect (safety_config.py). As on a node, a
# reconnection that fails is a "!disconnect" of its own.
from esphome import automation
import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.const import CONF_ID, CONF_ON_CONNECT, CONF_ON_DISCONNECT, CONF_PATH, CONF_TOPIC, CONF_TRIGGER_ID

CODEOWNERS = ["@sm26449"]
AUTO_LOAD = ["json"]

ns = cg.esphome_ns.namespace("mbg_test_mqtt")
TestMqtt = ns.class_("TestMqtt", cg.Component)
MessageTrigger = ns.class_("MessageTrigger", automation.Trigger.template(cg.JsonObjectConst))
LinkTrigger = ns.class_("LinkTrigger", automation.Trigger.template())
ConnectedCondition = ns.class_("ConnectedCondition", automation.Condition)


def _link():
    return automation.validate_automation({cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(LinkTrigger)})


CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(TestMqtt),
        cv.Required(CONF_PATH): cv.string,
        cv.Optional("on_json_message"): automation.validate_automation(
            {cv.GenerateID(CONF_TRIGGER_ID): cv.declare_id(MessageTrigger), cv.Required(CONF_TOPIC): cv.string}
        ),
        cv.Optional(CONF_ON_CONNECT): _link(),
        cv.Optional(CONF_ON_DISCONNECT): _link(),
    }
).extend(cv.COMPONENT_SCHEMA)


@automation.register_condition(
    "mbg_test_mqtt.connected", ConnectedCondition, cv.Schema({cv.GenerateID(): cv.use_id(TestMqtt)})
)
async def connected_to_code(config, condition_id, template_arg, args):
    return cg.new_Pvariable(condition_id, template_arg, await cg.get_variable(config[CONF_ID]))


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    cg.add(var.set_path(config[CONF_PATH]))
    for conf in config.get("on_json_message", []):
        trig = cg.new_Pvariable(conf[CONF_TRIGGER_ID], var, conf[CONF_TOPIC])
        await automation.build_automation(trig, [(cg.JsonObjectConst, "x")], conf)
    for key, up in ((CONF_ON_CONNECT, True), (CONF_ON_DISCONNECT, False)):
        for conf in config.get(key, []):
            trig = cg.new_Pvariable(conf[CONF_TRIGGER_ID], var, up)
            await automation.build_automation(trig, [], conf)
