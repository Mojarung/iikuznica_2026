"""Check the manual photo entry point or exercise an explicitly configured manual mode."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

import httpx


VEHICLE = {"vehicle_id": "O727CA198", "session_id": "S-0051"}
OTHER_VEHICLE = {"vehicle_id": "B418HK98", "session_id": "S-0009"}


class Acceptance:
    def __init__(self, client, report):
        self.client = client
        self.report = report

    def record(self, row):
        self.report.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.report.flush()

    def call(self, method, route, status, *, payload=None, photo=None, digest=None):
        if photo is None:
            response = self.client.request(method, route, json=payload)
        else:
            media_type = "image/png" if photo.suffix.lower() == ".png" else "image/jpeg"
            response = self.client.request(method, route, data=payload, files={"photo": (photo.name, photo.read_bytes(), media_type)})
        if response.headers.get("content-type", "").startswith("image/"):
            result = {"image_sha256": sha256(response.content).hexdigest()}
        else:
            try:
                result = response.json()
            except ValueError:
                result = response.text
        self.record({"method": method, "path": route, "status": response.status_code, "expected_status": status,
                     "request": payload, "photo_sha256": digest, "response": result})
        if response.status_code != status:
            raise ValueError(f"{method} {route}: HTTP {response.status_code}, expected {status}")
        return result

    def upload(self, route, state, photo, status, *, original_photo=None):
        id_ = str(uuid4())
        fields = {"version": str(state["version"]), "photo_id": id_, "caption": "Проверка механиком. Состояние неизвестно."}
        if original_photo:
            fields["inspection_photo_id"] = original_photo
        result = self.call("POST", route + "/photo-messages", status, payload=fields, photo=photo,
                           digest=sha256(photo.read_bytes()).hexdigest())
        return id_, result

    def run(self, args):
        capability = self.call("GET", "/dialogs/photo-capability", 200)
        if capability["enabled"] != (args.mode != "disabled"):
            raise ValueError("Photo capability differs from the selected mode")
        dialog = self.call("POST", "/dialogs", 201, payload=VEHICLE)
        route = f"/dialogs/{dialog['dialog_id']}"
        status = {"disabled": 404, "unavailable": 503, "manual": 200}[args.mode]
        photo_id, first = self.upload(route, dialog, args.photo, status)
        if args.mode != "manual":
            reopened = self.call("GET", route, 200)
            if reopened["messages"] or reopened["pending"] or reopened["version"] != dialog["version"]:
                raise ValueError("Failed upload unexpectedly changed dialog history")
            return

        photo_path = f"{route}/photos/{photo_id}"
        if first["messages"][-1].get("evidence"):
            raise ValueError("Received evidence before the mechanic confirmed the part")
        self.call("GET", photo_path, 200)
        confirmed = self.call("POST", photo_path + "/confirmation", 200, payload={
            "version": first["version"], "decision": "confirmed",
        })
        sources = confirmed["messages"][-1].get("evidence", [])
        if [item["pdf_page"] for item in sources] != [162] or sources[0].get("verified") is not True:
            raise ValueError("Expected verified PDF 162 after manual confirmation")
        page = self.call("GET", f"{route}/sources/{sources[0]['source_id']}/page", 200)
        if "image_sha256" not in page:
            raise ValueError("PDF page preview did not render")
        result = {"version": confirmed["version"], "result_id": str(uuid4()), "finding": "unclear",
                  "text": "По снятой помпе не могу подтвердить источник следа."}
        recorded = self.call("POST", photo_path + "/results", 200, payload=result)
        replay = self.call("POST", photo_path + "/results", 200, payload=result)
        if replay != recorded:
            raise ValueError("Result replay changed the conversation")
        followup_id, followup = self.upload(route, recorded, args.followup, 200, original_photo=photo_id)
        reopened = self.call("GET", route, 200)
        if reopened != followup or reopened["photo_inspection"]["latest_photo_id"] != followup_id:
            raise ValueError("Linked photo or history was not restored")
        pages = {item["pdf_page"] for message in reopened["messages"] for item in message.get("evidence", [])}
        if 223 in pages or reopened.get("ticket") or reopened.get("diagnosis"):
            raise ValueError("An unconfirmed finding became a service action")
        another = self.call("POST", "/dialogs", 201, payload=OTHER_VEHICLE)
        if another.get("photo_inspection"):
            raise ValueError("Photo context carried to a different vehicle")
        self.call("GET", f"/dialogs/{another['dialog_id']}/photos/{photo_id}", 404)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", required=True, help="Loopback URL including /api")
    parser.add_argument("--mode", required=True, choices=["disabled", "unavailable", "manual"])
    parser.add_argument("--photo", type=Path, required=True)
    parser.add_argument("--followup", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    url = httpx.URL(args.api)
    if url.scheme != "http" or url.host not in {"127.0.0.1", "::1", "localhost"}:
        parser.error("Use a loopback HTTP API")
    if args.mode == "manual" and not args.followup:
        parser.error("--followup is required in manual mode")
    with httpx.Client(base_url=url, timeout=20, trust_env=False) as client, args.output.open("x") as report:
        run = Acceptance(client, report)
        try:
            run.run(args)
        except (ValueError, KeyError, OSError, httpx.HTTPError) as error:
            run.record({"mode": args.mode, "success": False, "error": str(error)})
            print(error)
            return 1
        run.record({"mode": args.mode, "success": True})
        print(f"{args.mode}: checks passed")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
