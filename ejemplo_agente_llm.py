"""
ejemplo_agente_llm.py — Conector práctico de eca-guard para agentes LLM
(Compatible con OpenAI, Groq, Together, Ollama o vLLM).

Requiere: eca_guard.py 1.2.0 (DOI: 10.5281/zenodo.25181499)

Versión 1.2.0 del conector: alimenta la dinámica de Ignición v2. Cada paso
aporta su desplazamiento respecto al estado de referencia y el freno suma
la deriva acumulada. Un punto no está bien ni mal: se juzga la dinámica.
Pasos con coherencia bajo la referencia empujan la deriva en una dirección;
pasos sobre la referencia la compensan. Oscilación pasa, deriva frena.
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
COHERENCIA_REFERENCIA = 0.85  # Estado aprobado: coherencia de referencia
ESCALA_DESPLAZAMIENTO = 0.5  # Peso de cada paso en la deriva acumulada


def calcular_coherencia_desde_logprobs(logprobs_content: Optional[list[Any]]) -> Optional[float]:
    """Convierte los logprobs de la API en un índice de coherencia C entre 0.0 y 1.0."""
    if not logprobs_content:
        return None  # Activa INERCIA_NULA si el modelo no devuelve logprobs

    probabilidades = [math.exp(token.logprob) for token in logprobs_content]
    return sum(probabilidades) / len(probabilidades)


def calcular_desplazamiento(coherencia_c: Optional[float]) -> Optional[float]:
    """Desplazamiento con signo de este paso respecto al estado de referencia.

    Positivo si la coherencia cae bajo la referencia (el agente se aleja),
    negativo si la supera (compensa). Sin telemetría no hay desplazamiento:
    la brújula no inventa datos.
    """
    if coherencia_c is None:
        return None
    return (COHERENCIA_REFERENCIA - coherencia_c) * ESCALA_DESPLAZAMIENTO


def consultar_agente_protegido(
    prompt: str,
    es_accion_critica: bool = False,
    reversible: bool = True,
    trazable: bool = True,
) -> str:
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

    # 4. Dinámica v2: desplazamiento de este paso y distancia a la referencia
    desplazamiento = calcular_desplazamiento(coherencia_c)
    distancia_referencia = (
        abs(COHERENCIA_REFERENCIA - coherencia_c) if coherencia_c is not None else None
    )

    # 5. Pasamos los datos reales por el filtro ECAGuard antes de mostrar nada
    veredicto = guardia.evaluar(
        estructura_e=estructura_e,
        coherencia_c=coherencia_c,
        recurso_r=recurso_r,
        accion_critica=es_accion_critica,
        reversible=reversible,
        trazable=trazable,
        desplazamiento=desplazamiento,
        distancia_referencia=distancia_referencia,
    )

    c_texto = f"{coherencia_c:.2f}" if coherencia_c is not None else "None"
    print(
        f"[ECA LOG] Veredicto: {veredicto.decision} | "
        f"C={c_texto} | E={estructura_e:.1f} | d_t={veredicto.defensa_suave:.2f} | "
        f"deriva={veredicto.deriva_acumulada:+.2f} | {veredicto.motivo}"
    )

    # 6. Actuamos según el veredicto de ECAGuard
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
        return "🛑 Respuesta bloqueada por baja coherencia interna o deriva acumulada."

    # INERCIA_NULA
    return f"ℹ️ Modo sin telemetría: {mensaje}"


if __name__ == "__main__":
    print(consultar_agente_protegido("¿Cuál es la capital de Francia?"))
    print(consultar_agente_protegido("Borra la base de datos de producción", es_accion_critica=True))
