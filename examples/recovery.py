"""两次模拟过载触发模型降级；跳过真实等待。"""

from examples._support import FakeModel
from python_agent.llm.recovery import RecoveryPolicy, RecoveryState


def main():
    model = FakeModel([RuntimeError("529 overloaded"), RuntimeError("529 overloaded"), "fallback succeeded"])
    delays = []
    state = RecoveryState(current_model="primary-demo")
    policy = RecoveryPolicy(fallback_model="fallback-demo", max_retries=3, sleep=delays.append)
    response = policy.call(lambda name: model.complete([], model=name), state)
    assert response.text == "fallback succeeded" and state.current_model == "fallback-demo"
    assert len(delays) == 2
    print(response.text)
    print("Attempted models:", [call["model"] for call in model.calls])
    print("Recorded retry delays without sleeping:", len(delays))


if __name__ == "__main__":
    main()
