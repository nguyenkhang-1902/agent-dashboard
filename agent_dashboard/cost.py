from agent_dashboard.types import TurnResult


class CostAggregator:
    def __init__(self) -> None:
        self._by_agent: dict[str, float] = {}
        self._tokens: dict[str, int] = {}

    def add(self, agent_id: str, r: TurnResult) -> None:
        self._by_agent[agent_id] = self._by_agent.get(agent_id, 0.0) + r.cost_usd
        self._tokens[agent_id] = self._tokens.get(agent_id, 0) + r.input_tokens + r.output_tokens

    def per_agent(self, agent_id: str) -> float:
        return self._by_agent.get(agent_id, 0.0)

    def tokens_for(self, agent_id: str) -> int:
        return self._tokens.get(agent_id, 0)

    def total(self) -> float:
        return sum(self._by_agent.values())

    def total_tokens(self) -> int:
        return sum(self._tokens.values())

    def over_warn(self, threshold: float) -> bool:
        return self.total() > threshold
