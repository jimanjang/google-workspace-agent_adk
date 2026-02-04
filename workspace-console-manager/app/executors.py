import time


def run_remote(agent, node: dict, state: dict, retries: int = 2):
    payload = {}

    # requires → payload
    for key in node.get("requires", []):
        payload[key] = state[key]

    # mode 전달
    if "mode" in node:
        payload["mode"] = node["mode"]

    # retry + backoff
    for attempt in range(retries + 1):
        try:
            return agent.run(payload)
        except Exception as e:
            if attempt == retries:
                raise
            time.sleep(2**attempt)
