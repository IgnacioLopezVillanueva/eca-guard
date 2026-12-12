"""
eca_guard.py — Guardián ligero de control previo para agentes de IA / LLM
basado en la tríada ECA (Estructura, Coherencia, Acción) y los motores Ignición v3/v4.
Licencia sugerida para código: CC BY-NC 4.0.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Callable, Dict, Optional


class AprobacionHumanaRequeridaError(PermissionError):
    """Se lanza si se intenta aplicar un cambio crítico sin confirmación humana explícita."""


@dataclass
class PoliticaFreno:
    # Umbrales sobre coherencia interna C en [0.0, 1.0] (régimen Caja Blanca a priori)
    umbral_responder: float = 0.70
    umbral_acotar: float = 0.40
    umbral_defensa_alta: float = 0.80

    # Política logística suave (Ignición v4) para amortiguar cambios bruscos de defensa d_t
    theta: float = 115.0
    ancho_w: float = 2.5
    lambda_amort: float = 0.30


@dataclass
class EstadoGuardia:
    # E: estructura disponible / presupuesto de ciclo (None = canal inactivo / sin dato)
    estructura_e: Optional[float] = 100.0
    # C: coherencia interna estimada en [0.0, 1.0] (None = no evaluada sin penalizar)
    coherencia_c: Optional[float] = 1.0
    # d_t: defensa amortiguada en [0.0, 1.0] para evitar saltos bruscos
    defensa_d: float = 0.0
    # Parámetros activos y propuesta pendiente de validación humana
    parametros: Dict[str, float] = field(
        default_factory=lambda: {"umbral_responder": 0.70, "umbral_acotar": 0.40}
    )
    propuesta_pendiente: Optional[Dict[str, Any]] = None


@dataclass
class VeredictoGuardia:
    decision: str                   # "RESPONDER" | "ACOTAR" | "FRENAR" | "INERCIA_NULA"
    accion_viable: Optional[float]  # A_viable = C * E (None si E o C es None; 0.0 si alguno es 0.0)
    defensa_suave: float            # d_t amortiguado en [0.0, 1.0]
    requiere_aprobacion: bool = False
    motivo: str = ""


class ECAGuard:
    """
    Controlador previo antes de que un agente responda, actúe o modifique parámetros.

    Reglas clave:
    - None (Estado Nulo): ausencia de dato o canal inactivo; no castiga como fallo destructivo.
    - 0.0 (Cero Absoluto): anulación activa; colapsa A_viable a 0.0 y frena si aplica.
    - Defensa alta (d_suave >= 0.80): degrada como mínimo a ACOTAR (o FRENAR si C < umbral_acotar).
    - Cambios críticos: nunca se aplican solos; exigen confirmación humana explícita.
    """

    def __init__(
        self,
        estado: Optional[EstadoGuardia] = None,
        politica: Optional[PoliticaFreno] = None,
        confirmador_humano: Optional[Callable[[Dict[str, Any]], bool]] = None,
    ) -> None:
        self.estado = estado or EstadoGuardia()
        self.politica = politica or PoliticaFreno()
        self._confirmador_humano = confirmador_humano

    @staticmethod
    def calcular_accion_viable(
        estructura_e: Optional[float],
        coherencia_c: Optional[float],
    ) -> Optional[float]:
        """
        A_viable = C * E en régimen de Caja Blanca.
        - Si E es None o C es None -> None (sin penalización por dato ausente).
        - Si E == 0.0 o C == 0.0 -> 0.0 (cero absoluto).
        """
        if estructura_e is None or coherencia_c is None:
            return None
        if estructura_e < 0 or coherencia_c < 0:
            raise ValueError("E y C no pueden ser negativos.")
        if estructura_e == 0.0 or coherencia_c == 0.0:
            return 0.0
        return coherencia_c * estructura_e

    def actualizar_defensa_suave(self, recurso_r: Optional[float]) -> float:
        """
        Política logística causal amortiguada de Ignición v4:
        objetivo(R) = 1 / (1 + exp((R - theta) / w))
        d_t = d_{t-1} + lambda * (objetivo(R) - d_{t-1})
        """
        if recurso_r is None:
            return self.estado.defensa_d

        exponente = max(
            min((recurso_r - self.politica.theta) / self.politica.ancho_w, 60.0),
            -60.0,
        )
        objetivo = 1.0 / (1.0 + math.exp(exponente))
        d_nuevo = self.estado.defensa_d + self.politica.lambda_amort * (
            objetivo - self.estado.defensa_d
        )
        self.estado.defensa_d = max(0.0, min(1.0, d_nuevo))
        return self.estado.defensa_d

    def evaluar(
        self,
        estructura_e: Optional[float],
        coherencia_c: Optional[float],
        recurso_r: Optional[float] = None,
        accion_critica: bool = False,
    ) -> VeredictoGuardia:
        """Evalúa una consulta o paso de agente antes de ejecutarlo."""
        self.estado.estructura_e = estructura_e
        self.estado.coherencia_c = coherencia_c
        d_suave = self.actualizar_defensa_suave(recurso_r)

        a_viable = self.calcular_accion_viable(estructura_e, coherencia_c)

        # Caso 1: Estado Nulo (canal inactivo / sin medición) -> sin castigo destructivo
        if estructura_e is None or coherencia_c is None:
            return VeredictoGuardia(
                decision="INERCIA_NULA",
                accion_viable=a_viable,
                defensa_suave=d_suave,
                requiere_aprobacion=accion_critica,
                motivo="Estado nulo (None): canal inactivo o dato ausente sin penalización.",
            )

        # Caso 2: Cero Absoluto (0.0) -> fallo estructural / anulación activa
        if estructura_e == 0.0 or coherencia_c == 0.0:
            return VeredictoGuardia(
                decision="FRENAR",
                accion_viable=0.0,
                defensa_suave=max(d_suave, 1.0),
                requiere_aprobacion=accion_critica,
                motivo="Cero absoluto (0.0): colapso de viabilidad (A_viable = 0.0).",
            )

        # Caso 3: Umbrales de Caja Blanca sobre coherencia C + filtro de defensa alta
        u_resp = self.estado.parametros.get("umbral_responder", self.politica.umbral_responder)
        u_acot = self.estado.parametros.get("umbral_acotar", self.politica.umbral_acotar)
        defensa_alta = d_suave >= self.politica.umbral_defensa_alta

        if accion_critica:
            return VeredictoGuardia(
                decision="FRENAR",
                accion_viable=a_viable,
                defensa_suave=d_suave,
                requiere_aprobacion=True,
                motivo="Acción crítica marcada: requiere aprobación humana explícita.",
            )

        if coherencia_c < u_acot:
            return VeredictoGuardia(
                decision="FRENAR",
                accion_viable=a_viable,
                defensa_suave=d_suave,
                requiere_aprobacion=False,
                motivo=f"Coherencia baja (C={coherencia_c:.2f} < {u_acot:.2f}): freno preventivo.",
            )

        if coherencia_c >= u_resp and not defensa_alta:
            return VeredictoGuardia(
                decision="RESPONDER",
                accion_viable=a_viable,
                defensa_suave=d_suave,
                requiere_aprobacion=False,
                motivo=f"Coherencia C={coherencia_c:.2f} >= {u_resp:.2f} y defensa contenida.",
            )

        motivo_acotar = (
            f"Defensa alta (d={d_suave:.2f} >= {self.politica.umbral_defensa_alta:.2f}) por tensión de recurso: acotar respuesta."
            if defensa_alta and coherencia_c >= u_resp
            else f"Coherencia intermedia C={coherencia_c:.2f} en [{u_acot:.2f}, {u_resp:.2f}): acotar/pedir datos."
        )
        return VeredictoGuardia(
            decision="ACOTAR",
            accion_viable=a_viable,
            defensa_suave=d_suave,
            requiere_aprobacion=False,
            motivo=motivo_acotar,
        )

    def proponer_cambio_critico(self, nombre_parametro: str, nuevo_valor: float) -> Dict[str, Any]:
        """Registra una propuesta de cambio crítico sin aplicarla automáticamente."""
        propuesta = {
            "parametro": nombre_parametro,
            "valor_actual": self.estado.parametros.get(nombre_parametro),
            "valor_propuesto": nuevo_valor,
            "aprobado": False,
        }
        self.estado.propuesta_pendiente = propuesta
        return propuesta

    def aplicar_cambio_critico(self, aprobado_por_humano: bool = False) -> Dict[str, float]:
        """
        Bloqueo duro de aprobación humana (Ignición v3):
        jamás aplica un cambio crítico si aprobado_por_humano no es True de forma explícita.
        """
        if self.estado.propuesta_pendiente is None:
            raise ValueError("No hay ninguna propuesta crítica pendiente.")

        autorizado = bool(aprobado_por_humano)
        if not autorizado and self._confirmador_humano is not None:
            autorizado = bool(self._confirmador_humano(self.estado.propuesta_pendiente))

        if not autorizado:
            raise AprobacionHumanaRequeridaError(
                "Bloqueo activo: se requiere aprobación humana explícita (aprobado_por_humano=True)."
            )

        prop = self.estado.propuesta_pendiente
        self.estado.parametros[prop["parametro"]] = float(prop["valor_propuesto"])
        prop["aprobado"] = True
        self.estado.propuesta_pendiente = None
        return dict(self.estado.parametros)


if __name__ == "__main__":
    guardia = ECAGuard()

    # 1. Acción normal: estructura E=100, coherencia alta C=0.90, recurso R=140
    v_normal = guardia.evaluar(estructura_e=100.0, coherencia_c=0.90, recurso_r=140.0)
    print("1. Normal:", v_normal)

    # 2. Acción dudosa: coherencia intermedia C=0.52, recurso R=125
    v_dudosa = guardia.evaluar(estructura_e=100.0, coherencia_c=0.52, recurso_r=125.0)
    print("2. Dudosa:", v_dudosa)

    # 3. Cambio crítico bloqueado sin confirmación humana
    propuesta = guardia.proponer_cambio_critico("umbral_responder", 0.50)
    v_critica = guardia.evaluar(
        estructura_e=100.0,
        coherencia_c=0.95,
        recurso_r=130.0,
        accion_critica=True,
    )
    print("3. Crítica evaluada:", v_critica, "| Propuesta:", propuesta)
    try:
        guardia.aplicar_cambio_critico(aprobado_por_humano=False)
    except AprobacionHumanaRequeridaError as exc:
        print("   Bloqueo confirmado:", exc)
