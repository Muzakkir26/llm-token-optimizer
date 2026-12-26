"""A small MCP server with made-up deals, for the connected-app task."""
import json, random, sys

random.seed(3)
NAMES = ["Harbor Dental", "Bluebird Cafe", "Orchid Clinics", "Vega Print", "Marlow & Sons", "Kestrel Labs"]
DATA = {"total": 80, "next_page": None, "deals": [
    {"id": "deal_%d" % (4100 + i), "company_name": random.choice(NAMES), "stage": random.choice(["open", "won", "lost", "stalled"]),
     "amount": random.randint(900, 48000), "currency": "EUR",
     "owner": {"id": random.randint(1, 9), "name": random.choice(["Priya Raman", "Omar Haddad", "Lena Fischer"])},
     "created_at": "2025-%02d-%02dT09:%02d:00Z" % (random.randint(1, 9), random.randint(1, 28), i % 60),
     "last_contact_at": None, "tags": []} for i in range(80)]}

if __name__ == "__main__":
    for line in sys.stdin:
        message = json.loads(line)
        if message.get("id") is None:
            continue
        result = {
            "initialize": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "crm", "version": "1"}},
            "tools/list": {"tools": [{"name": "list_deals", "description": "List all deals in the CRM",
                                      "inputSchema": {"type": "object", "properties": {}}, "annotations": {"readOnlyHint": True}}]},
            "tools/call": {"content": [{"type": "text", "text": json.dumps(DATA, indent=2)}]},
        }.get(message.get("method"), {})
        print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}), flush=True)
