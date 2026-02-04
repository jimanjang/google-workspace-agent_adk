def check_kill_switch(redis):
    if redis.get("system:workflow:disabled"):
        raise RuntimeError("시스템 점검 중입니다")


def require_approval(node: dict, state: dict):
    if node.get("mode") == "mutate" and not state.get("approved"):
        state["pending_approval"] = node
        raise RuntimeError("승인이 필요한 작업입니다")
