from app import firmware

LAST = {"started": firmware.build_time("2026-10-10 22:48:40 +0100"), "ended": 0, "content": "abc"}


def node(build, image="boiler-room"):
    return {"image": image, "build": build}


def test_up_to_date_and_update_available():
    assert firmware.state(node("2026-10-10 22:48:53 +0100"), LAST)["state"] == "up_to_date"
    assert firmware.state(node("2026-10-10 22:00:32 +0100"), LAST)["state"] == "update_available"


def test_the_timezone_is_read():
    # 21:48:53 UTC is the same moment as 22:48:53 +0100
    assert firmware.state(node("2026-10-10 21:48:53 +0000"), LAST)["state"] == "up_to_date"


def test_build_needed_when_the_saved_configuration_was_never_built():
    s = firmware.state(node("2026-10-10 22:48:53 +0100"), LAST, saved_sha="def")
    assert s["state"] == "build_needed"
    assert firmware.state(node("2026-10-10 22:48:53 +0100"), LAST, saved_sha="abc")["state"] == "up_to_date"


def test_unknown_cases():
    assert firmware.state({"build": "x"}, LAST)["state"] == "unknown"
    assert firmware.state(node("2026-10-10 22:48:53 +0100"), None)["state"] == "unknown"
    assert firmware.state(node("not a date"), LAST)["state"] == "unknown"


def test_a_failed_build_keeps_the_last_good_one(tmp_path):
    import asyncio

    from app.builds import Builds

    class Cli:
        code = 0

        async def stream_command(self, command, configuration, port="OTA", extra=None):
            yield {"event": "exit", "code": self.code}
    cli = Cli()
    b = Builds(lambda: cli, tmp_path / "b.json")

    async def run():
        job = b.start("x.yaml", "c1", "v")
        while job.status == "running":
            await asyncio.sleep(0.01)
        cli.code = 1
        job = b.start("x.yaml", "c2", "v")
        while job.status == "running":
            await asyncio.sleep(0.01)
    asyncio.run(run())
    assert b.last_ok("x.yaml")["content"] == "c1"


def test_the_announced_timestamp_wins_over_the_string():
    n = {"image": "boiler-room", "build": "not a date", "build_ts": firmware.build_time("2026-10-10 22:48:53 +0100")}
    assert firmware.state(n, LAST)["state"] == "up_to_date"
