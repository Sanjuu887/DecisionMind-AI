import asyncio

import pytest

from app.services.capability_registry import build_default_capability_registry
from app.services.meta_agent import MetaAgentPlan, MetaAgentPlanner, PlannedAgent


def test_verification_role_is_bound_to_verification_capability() -> None:
    class Inference:
        async def generate_structured(self, prompt, response_model):
            assert "allowlist" in prompt
            assert "verification" in prompt
            assert response_model is MetaAgentPlan
            return MetaAgentPlan(
                team_name="Coffee comparison team",
                agents=[
                    PlannedAgent(
                        agent_id="cost-analysis",
                        display_name="Cost Analysis",
                        role="Cost Analyst",
                        responsibility="Compare supported costs.",
                        objective="Identify cost differences between the named options.",
                        task_scope=["Use the current task and its evidence."],
                        required_capabilities=["alternative_comparison"],
                    ),
                    PlannedAgent(
                        agent_id="verification",
                        display_name="Independent Evidence Validator",
                        role="Verification Specialist",
                        responsibility="Check the findings and unresolved evidence gaps.",
                        objective="Report unsupported findings without recommendations.",
                        task_scope=["Validate only persisted prerequisite outputs."],
                        required_capabilities=["alternative_comparison"],
                    ),
                ],
            )

    planner = MetaAgentPlanner(Inference())  # type: ignore[arg-type]
    plan = asyncio.run(
        planner.plan(
            {
                "task_type": "COMPARISON",
                "alternatives": ["neighborhood coffee shop", "mobile coffee cart"],
            },
            ["alternative_comparison", "verification"],
        )
    )

    verification_agent = next(
        agent for agent in plan.agents if agent.agent_id == "verification"
    )
    assert verification_agent.required_capabilities == ["verification"]
    assert verification_agent.dependencies == ["cost-analysis"]


def test_evidence_research_gets_verifier_even_when_intent_type_is_misclassified() -> None:
    class Inference:
        async def generate_structured(self, prompt, response_model):
            return MetaAgentPlan(
                team_name="Research team",
                agents=[
                    PlannedAgent(
                        agent_id="source-research",
                        display_name="Source Researcher",
                        role="Evidence Research Specialist",
                        responsibility="Retrieve relevant official sources.",
                        objective="Find current evidence for the task.",
                        task_scope=["Use only the current research prompt."],
                        required_capabilities=["evidence_retrieval"],
                    )
                ],
            )

    plan = asyncio.run(
        MetaAgentPlanner(Inference()).plan(  # type: ignore[arg-type]
            {
                "task_type": "PLANNING",
                "alternatives": [],
                "problem_statement": "Research current government requirements.",
            },
            ["evidence_retrieval", "verification"],
        )
    )

    verifier = next(
        agent for agent in plan.agents if "verification" in agent.required_capabilities
    )
    assert verifier.agent_id == "independent-verifier"
    assert verifier.dependencies == ["source-research"]


def test_complex_multidomain_plan_adds_critic_after_specialists() -> None:
    class Inference:
        async def generate_structured(self, prompt, response_model):
            assert "COMPLEX" in prompt
            assert "FINANCE" in prompt
            return MetaAgentPlan(
                team_name="Startup planning team",
                agents=[
                    PlannedAgent(
                        agent_id="business-analysis",
                        display_name="Business Analyst",
                        role="Startup Business Specialist",
                        responsibility="Assess the supplied startup plan.",
                        objective="Identify relevant business considerations.",
                        task_scope=["Use only the supplied task and evidence."],
                        required_capabilities=["local_llm_reasoning"],
                    )
                ],
            )

    plan = asyncio.run(
        MetaAgentPlanner(Inference()).plan(  # type: ignore[arg-type]
            {
                "task_type": "DECISION",
                "complexity": "COMPLEX",
                "domains": ["BUSINESS", "FINANCE"],
                "alternatives": [],
            },
            ["local_llm_reasoning", "critic_review"],
        )
    )

    critic = next(
        agent for agent in plan.agents if "critic_review" in agent.required_capabilities
    )
    specialist = next(
        agent for agent in plan.agents if agent.agent_id == "business-analysis"
    )
    assert critic.dependencies == [specialist.agent_id]


def test_meta_agent_plan_rejects_cyclic_dependencies() -> None:
    agent_a = PlannedAgent(
        agent_id="agent-a",
        display_name="Analyst A",
        role="Analyst",
        responsibility="Review the supplied task.",
        objective="Return a bounded finding.",
        task_scope=["Use only the supplied context."],
        required_capabilities=["local_llm_reasoning"],
        dependencies=["agent-b"],
    )
    agent_b = PlannedAgent(
        agent_id="agent-b",
        display_name="Analyst B",
        role="Analyst",
        responsibility="Review the supplied task.",
        objective="Return a bounded finding.",
        task_scope=["Use only the supplied context."],
        required_capabilities=["local_llm_reasoning"],
        dependencies=["agent-a"],
    )

    with pytest.raises(ValueError, match="cyclic dependencies"):
        MetaAgentPlan(
            team_name="Invalid cyclic team",
            agents=[agent_a, agent_b],
        ).to_team_specification(build_default_capability_registry())
