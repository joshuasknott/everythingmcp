"""Hitch local tool example. Read one JSON object and return one JSON result."""
import json
import sys


def main():
    data = json.loads(sys.stdin.buffer.readline(65537))
    if not isinstance(data, dict) or set(data) != {'text'} or not isinstance(data['text'], str):
        raise SystemExit(2)
    print(json.dumps({'words': len(data['text'].split())}))


if __name__ == '__main__':
    main()
