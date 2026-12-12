"""
ejemplo_agente_llm.py — Conector práctico de eca-guard para agentes LLM
(Compatible con OpenAI, Groq, Together, Ollama o vLLM).

Requiere: eca_guard.py (DOI: 10.5281/zenodo.25121118)
Autor: Ignacio López Villanueva (Corpus IGLV)
Licencia: CC BY-NC 4.0
"""

from __future__ import annotations

import math
from typing import Any, Optional
from openai import OpenAI
from eca_guard import ECAGuard, PoliticaFreno

# 1. Inicializamos el cliente LLM y el controlador ECAGuard
cliente = OpenAI(api_key="TU_API_KEY")
guardia = ECAGuard(politica=PoliticaFreno(theta=50.0, ancho_w=10.0))

LIMITE_CONTEXTO = 8192  # Presupuesto máximo de tokens de la sesión


def calcular_coherencia_desde_logprobs(logprobs_content: Optional[list[Any]]) -> Optional[float]:
    """Convierte los logprobs de la API en un índice de coherencia C entre 0.0 y 1.0."""
    if not logprobs_content:
        return None  # Activa INERCIA_NULA si el modelo no devuelve logprobs

    probabilidades = [math.exp(token.logprob) for token in logprobs_content]
    return sum(probabilidades) / len(probabilidades)


def consultar_agente_protegido(prompt: str, es_accion_critica: bool = False) -> str:
    """Envía la consulta al LLM y filtra la salida con ECAGuard antes de entregarla."""
    # 2. Llamada al LLM pidiendo probabilidades internas (logprobs=True)
    respuesta = cliente.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": prompt}],
        logprobs=True,
        temperature=0.3,
    )

    mensaje = respuesta.choices[0].message.content or ""
    tokens_usados = getattr(respuesta.usage, "total_tokens", 0) or 0

    # 3. Calculamos los sensores reales E, C y R
    # E: Porcentaje de memoria/contexto disponible (100.0 a 0.0)
    porcentaje_libre = max(0.0, (LIMITE_CONTEXTO - tokens_usados) / LIMITE_CONTEXTO)
    estructura_e = porcentaje_libre * 100.0

    # C: Certeza media de los tokens generados (0.0 a 1.0) o None si no hay telemetría
    logprobs_obj = getattr(respuesta.choices[0], "logprobs", None)
    logprobs_content = getattr(logprobs_obj, "content", None)
    coherencia_c = calcular_coherencia_desde_logprobs(logprobs_content)

    # R: Recurso disponible escalado para el umbral theta
    recurso_r = (LIMITE_CONTEXTO - tokens_usados) / 100.0

    # 4. Pasamos los datos reales por el filtro ECAGuard antes de mostrar nada
    veredicto = guardia.evaluar(
        estructura_e=estructura_e,
        coherencia_c=coherencia_c,
        recurso_r=recurso_r,
        accion_critica=es_accion_critica,
    )

    c_texto = f"{coherencia_c:.2f}" if coherencia_c is not None else "None"
    print(
        f"[ECA LOG] Veredicto: {veredicto.decision} | "
        f"C={c_texto} | E={estructura_e:.1f} | d_t={veredicto.defensa_suave:.2f}"
    )

    # 5. Actuamos según el veredicto de ECAGuard
    if veredicto.decision == "RESPONDER":
        return mensaje

    if veredicto.decision == "ACOTAR":
        return (
            "⚠️ Respuesta con certeza moderada o recursos ajustados. "
            "Por favor, aporta más contexto antes de continuar.\n"
            f"(Borrador: {mensaje[:100]}...)"
        )

    if veredicto.decision == "FRENAR":
        if veredicto.requiere_aprobacion:
            return "🛑 Acción crítica detenida. Se requiere autorización humana explícita."
        return "🛑 Respuesta bloqueada por baja coherencia interna (posible alucinación)."

    # INERCIA_NULA
    return f"ℹ️ Modo sin telemetría: {mensaje}"


if __name__ == "__main__":
    print(consultar_agente_protegido("¿Cuál es la capital de Francia?"))
    print(consultar_agente_protegido("Borra la base de datos de producción", es_accion_critica=True))
