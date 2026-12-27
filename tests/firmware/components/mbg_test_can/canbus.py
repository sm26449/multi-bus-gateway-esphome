import esphome.codegen as cg
from esphome.components import canbus
import esphome.config_validation as cv
from esphome.const import CONF_ID, CONF_PATH

ns = cg.esphome_ns.namespace("mbg_test_can")
TestCan = ns.class_("TestCan", canbus.CanbusComponent)

CONFIG_SCHEMA = canbus.CANBUS_SCHEMA.extend(
    {cv.GenerateID(): cv.declare_id(TestCan), cv.Required(CONF_PATH): cv.string, cv.Optional("mode"): cv.string}
)


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await canbus.register_canbus(var, config)
    cg.add(var.set_path(config[CONF_PATH]))
