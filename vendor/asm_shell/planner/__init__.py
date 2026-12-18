"""ASM Planner — camada semântica ACIMA do ASM Scene Engine.

text/topic → PlannerAdapter → ASMStoryboardPlan v1 → compiler
determinístico → SceneSpec + NarrationScript + NarrationSyncPlan →
pipeline existente de geração (Fase 9C2/9D).

O Scene Engine permanece LLM-free; toda lógica de provider fica aqui.
"""
