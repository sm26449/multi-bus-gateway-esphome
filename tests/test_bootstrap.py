import pytest

from app import bootstrap


@pytest.mark.parametrize("family", list(bootstrap.FAMILIES))
def test_every_family_has_a_complete_image(family):
    y = bootstrap.bootstrap_yaml(family, "192.0.2.10", 1883, "4MB")
    platform = bootstrap.FAMILIES[family]["platform"]
    assert f"\n{platform}:\n  board: {bootstrap.board_for(family, '4MB')}\n" in y
    assert "name_add_mac_suffix: true" in y and f"mbg_family: {family}\n" in y
    assert "packages:\n  mbg: !include .mbg-core.yaml\n" in y
    assert "ssid: !secret" not in y and "wifi_password" not in y   # no network baked in
    assert bootstrap.content_hash(y)


def test_the_core_carries_everything_a_node_needs():
    c = bootstrap.core_yaml("192.0.2.10", 1883, "http://192.0.2.10:8091")
    assert "\nwifi:" not in c and "improv_serial" not in c.split("# Everything below")[0]   # the network is per board
    for must in ("broker: 192.0.2.10", "port: 1883",
                 "!secret mbg_ota_password", "!secret mbg_mqtt_password",
                 '"mbg/nodes/" + get_mac_address() + "/announce"', "retain: true",
                 'root["image"] = "${mbg_image}";', 'root["firmware"] = "${mbg_firmware}";'):
        assert must in c
    body = [ln for ln in c.splitlines() if not ln.lstrip().startswith("#")]
    assert not any("@@" in ln for ln in body)                      # every placeholder filled
    assert "@@BROKER@@" in c                                        # the template's notes stay notes


def test_a_changed_core_changes_every_image():
    a = bootstrap.bootstrap_yaml("esp32", "10.0.0.1", 1883, "", "http://10.0.0.1:8091")
    b = bootstrap.bootstrap_yaml("esp32", "10.0.0.1", 1883, "", "http://10.0.0.1:9000")
    assert bootstrap.content_hash(a) != bootstrap.content_hash(b)
    assert a.split("\n", 2)[2] == b.split("\n", 2)[2]              # same body: only the core differs


def test_the_hash_follows_the_content():
    a = bootstrap.bootstrap_yaml("esp32", "10.0.0.1")
    assert bootstrap.content_hash(a) == bootstrap.content_hash(bootstrap.bootstrap_yaml("esp32", "10.0.0.1"))
    assert bootstrap.content_hash(a) != bootstrap.content_hash(bootstrap.bootstrap_yaml("esp32", "10.0.0.2"))


def test_esp8266_flash_picks_the_board_and_the_name():
    assert bootstrap.board_for("esp8266", "1MB") == "esp01_1m"
    assert bootstrap.board_for("esp8266", "4MB") == "d1_mini"
    assert bootstrap.config_name("esp8266", "1MB") == "mbg-bootstrap-esp8266-1mb.yaml"
    assert bootstrap.config_name("esp32") == "mbg-bootstrap-esp32.yaml"
    assert bootstrap.config_name("esp32", "4MB") == "mbg-bootstrap-esp32.yaml"   # flash only matters for 8266


def test_a_family_or_broker_that_cannot_work_is_refused():
    with pytest.raises(ValueError):
        bootstrap.bootstrap_yaml("esp32h2", "10.0.0.1")
    with pytest.raises(ValueError):
        bootstrap.bootstrap_yaml("esp32", "")


def test_chip_names_map_to_families():
    assert bootstrap.family_for_chip("ESP32-C3") == "esp32c3"
    assert bootstrap.family_for_chip("ESP32-H2") is None


def test_secrets_merge_touches_only_our_keys():
    existing = 'wifi_ssid: "home"\nmbg_ota_password: "old"\n# a comment\n'
    text, changed = bootstrap.merge_secrets(existing, {"mbg_ota_password": "old", "mbg_mqtt_username": "u"})
    assert 'wifi_ssid: "home"' in text and "# a comment" in text
    assert changed == ["mbg_mqtt_username"]
    text2, changed2 = bootstrap.merge_secrets(text, {"mbg_ota_password": "old", "mbg_mqtt_username": "u"})
    assert changed2 == [] and text2 == text


def test_secret_values_round_trip_quotes():
    text, _ = bootstrap.merge_secrets("", {"mbg_mqtt_password": 'p"a\\ss'})
    assert bootstrap.secret_value(text, "mbg_mqtt_password") == 'p"a\\ss'
    assert bootstrap.secret_value(text, "missing") is None


def test_every_image_has_its_own_build_folder():
    names = {bootstrap.node_name(f, fl) for f in bootstrap.FAMILIES for fl in ("1MB", "4MB")}
    assert len(names) == len(bootstrap.FAMILIES) + 1           # the 8266 twice, once per flash
    assert bootstrap.node_name("esp8266", "1MB") == "mbg-esp8266-1mb"
    assert "name: mbg-esp32c3\n" in bootstrap.bootstrap_yaml("esp32c3", "10.0.0.1")
    assert all(len(n) + 7 <= 31 for n in names)                  # hostname room for the -xxxxxx suffix


def test_the_node_page_is_left_out_only_where_flash_is_short():
    assert "web_server:" in bootstrap.bootstrap_yaml("esp32", "10.0.0.1")
    assert "password: !secret mbg_web_password" in bootstrap.bootstrap_yaml("esp32", "10.0.0.1")
    assert "web_server:" in bootstrap.bootstrap_yaml("esp8266", "10.0.0.1", 1883, "4MB")
    assert "web_server:" not in bootstrap.bootstrap_yaml("esp8266", "10.0.0.1", 1883, "1MB")


def test_nothing_is_published_outside_the_nodes_namespace():
    y = bootstrap.core_yaml("10.0.0.1")
    assert "  birth_message:\n  will_message:\n" in y           # <name>/status is outside mbg/nodes/
    assert "discovery: false" in y and "log_topic: null" in y


def test_the_core_carries_defaults_a_configuration_may_override():
    c = bootstrap.core_yaml("10.0.0.1")
    assert 'substitutions:\n  mbg_extra_commands: ""\n' in c        # an older configuration keeps compiling


def test_the_basic_image_sets_up_wifi_itself():
    y = bootstrap.bootstrap_yaml("esp32", "10.0.0.1")
    assert "wifi:\n  ap:\n    ssid: \"MBG node setup\"\n" in y and "improv_serial:" in y and "captive_portal:" in y
    y8 = bootstrap.bootstrap_yaml("esp8266", "10.0.0.1", 1883, "4MB")
    assert y8.count("\nwifi:") == 1 and "  min_auth_mode: WPA2\n" in y8          # one wifi block, with the floor


W5500 = {"type": "W5500", "clk_pin": "GPIO42", "mosi_pin": "GPIO43", "miso_pin": "GPIO44", "cs_pin": "GPIO15",
         "interrupt_pin": "GPIO2", "reset_pin": "GPIO1"}


def test_network_variants():
    eth = bootstrap.network_yaml("ethernet", W5500)
    assert "ethernet:\n  type: W5500\n  clk_pin: GPIO42\n" in eth and "wifi:" not in eth and "improv" not in eth
    both = bootstrap.network_yaml("wifi+ethernet", W5500)
    assert "ethernet:" in both and "improv_serial:" in both and "network:\n  priority: [ethernet, wifi]\n" in both
    for bad in (("ethernet", None), ("ethernet", {"cs_pin": 5}), ("lte", None)):
        with pytest.raises(ValueError):
            bootstrap.network_yaml(*bad)


def test_an_ethernet_boards_pins_are_reserved():
    from app import boards
    chips = boards.load_chips()
    prof = {"id": "eth_board", "name": "E", "family": "esp32s3", "board": "esp32-s3-devkitc-1",
            "sources": [{"what": "x", "url": "y"}], "network": "wifi+ethernet", "ethernet": W5500,
            "fixed": [{"kind": "relay", "id": "r1", "name": "R1", "gpio": 15}]}
    assert any("R1: GPIO15 is already Ethernet (W5500)" in e for e in boards.check_profile(prof, chips))
    prof["fixed"] = []
    pins = {p["gpio"]: p for p in boards.pins_of(prof, chips)}
    assert pins[42]["state"] == "reserved" and pins[42]["why"] == "Ethernet (W5500)"
    assert boards.check_profile(dict(prof, ethernet=None), chips)


def test_the_core_is_valid_yaml_with_its_lambdas_inside_their_blocks():
    import yaml

    class L(yaml.SafeLoader):
        pass
    L.add_multi_constructor("!", lambda loader, suffix, node: None)          # !secret, !lambda …
    core = bootstrap.core_yaml("10.0.0.1")
    doc = yaml.load(core, Loader=L)
    payload = next(s for s in doc["script"] if s["id"] == "mbg_announce")["then"][0]["if"]["then"][0]
    assert "#ifdef USE_WIFI" in payload["mqtt.publish_json"]["payload"]     # the directive stayed in the lambda
