"""Portable smoke test. --render exercises a full offline video in an empty directory."""

import os, tempfile, argparse, socket
from unittest.mock import patch


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--render", action="store_true")
    opts = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="media-check-") as temp:
        os.environ["STUDIO_DATA"] = temp
        os.environ["STUDIO_ALLOW_CLOUD"] = "0"
        os.environ["STUDIO_ALLOW_PUBLISH"] = "0"
        import ledger as db, operations as ops, studio, writer

        with patch.object(
            socket.socket, "connect", side_effect=RuntimeError("Offline smoke test")
        ):
            db.init()
            client = studio.app.test_client()

            def get(path):
                return client.get(path, base_url=studio.URL)

            for file in ["/", "/app.js", "/style.css"]:
                res = get(file)
                assert res.status_code == 200
                res.close()
            state = get("/state").get_json()
            assert len(state["profiles"]) >= 3 and not state["jobs"]
            print(
                state["engine"],
                "profiles",
                len(state["profiles"]),
                "model",
                writer.available(),
            )
            if opts.render:
                uid = ops.act("demo", {"category": "科技"})
                j = get("/state").get_json()["jobs"][0]
                assert j["ready"] and j["info"]["verification"]["ok"]
                assert len(j["previews"]) == 3 and not j["receipts"]
                assert not j["metrics"] and j["finance"]["profit"] is None
                for file in ["video.mp4", "cover.jpg", "captions.srt"]:
                    res = get("/media/" + uid + "/" + file)
                    assert res.status_code == 200 and res.content_length > 0
                    res.close()
                print(
                    "Fresh render",
                    j["info"]["duration"],
                    "seconds. Previews:",
                    list(j["previews"]),
                )
            print("PASS")


if __name__ == "__main__":
    main()
