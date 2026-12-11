import argparse
import json
import urllib.request


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--out", default="loadtest/ids.json")
    args = parser.parse_args()

    channels = ("video", "audio", "chat")
    ids = []
    for i in range(args.count):
        body = json.dumps(
            {
                "patient_code": f"LOAD-{i:04d}",
                "doctor": f"Doctor {i % 7}",
                "channel": channels[i % 3],
                "started_at": "2026-03-01T09:30:00+00:00",
                "duration_min": 5 + (i % 17) * 5,
                "status": "scheduled",
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            f"{args.url}/telemed-sessions", data=body, headers={"Content-Type": "application/json"}, method="POST"
        )
        with urllib.request.urlopen(request) as response:
            ids.append(json.load(response)["id"])

    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(ids, handle)
    print(f"створено {len(ids)} записів, ідентифікатори збережено в {args.out}")


if __name__ == "__main__":
    main()
