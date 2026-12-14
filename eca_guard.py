"""
eca_guard.py — Guardián ligero de control previo para agentes de IA / LLM
basado en la tríada ECA (Estructura, Coherencia, Acción) y en Ignición v1-v7.
Versión 1.2.0: añade la dinámica de v2 (deriva acumulada por separatividad
aditiva y distancia al estado de referencia) sobre las invariantes de v5
(prioridad de la acción nula, veto a lo irreversible o no trazable), el límite
de intentos y estado explícito de v6, y la parsimonia de v7.
Un punto no está bien ni mal: lo que se juzga es la dinámica.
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

    # Invariantes Ignición v5/v6: límite de intentos consecutivos sin
    # RESPONDER antes de exigir aprobación humana (evita probar variantes
    # hasta que una pase; una respuesta normal reinicia la cuenta).
    limite_intentos: int = 3

    # Dinámica Ignición v2: deriva acumulada (suma con signo de los
    # desplazamientos de cada paso) y distancia al estado de referencia.
    # La direccionalidad |deriva|/recorrido distingue deriva (cerca de 1)
    # de oscilación (cerca de 0). Umbrales preliminares, sin calibrar en
    # producción: cada dominio debe fijar los suyos.
    umbral_deriva_acotar: float = 0.60
    umbral_deriva_frenar: float = 1.00
    umbral_direccionalidad: float = 0.70
    umbral_distancia_acotar: float = 0.70
    umbral_distancia_frenar: float = 1.00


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
    # Intentos consecutivos sin RESPONDER en la sesión actual (estado
    # explícito, sin memoria oculta entre sesiones).
    intentos_sesion: int = 0
    # Dinámica: suma con signo de desplazamientos y recorrido total.
    deriva_acumulada: float = 0.0
    recorrido_acumulado: float = 0.0


@dataclass
class VeredictoGuardia:
    decision: str                   # "RESPONDER" | "ACOTAR" | "FRENAR" | "INERCIA_NULA"
    accion_viable: Optional[float]  # A_viable = C * E (None si E o C es None; 0.0 si alguno es 0.0)
    defensa_suave: float            # d_t amortiguado en [0.0, 1.0]
    requiere_aprobacion: bool = False
    motivo: str = ""
    deriva_acumulada: float = 0.0
    direccionalidad: float = 0.0


class ECAGuard:
    """
    Controlador previo antes de que un agente responda, actúe o modifique parámetros.

    Reglas clave:
    - None (Estado Nulo): ausencia de dato o canal inactivo; no castiga como fallo destructivo.
    - 0.0 (Cero Absoluto): anulación activa; colapsa A_viable a 0.0 y frena si aplica.
    - Defensa alta (d_suave >= 0.80): degrada como mínimo a ACOTAR (o FRENAR si C < umbral_acotar).
    - Cambios críticos: nunca se aplican solos; exigen confirmación humana explícita.
    - Invariantes v5: acción nula prioritaria; lo irreversible o no trazable
      se veta y exige aprobación humana, esté o no marcado como crítico.
    - Límite v6: superados los intentos por sesión, frena y pide aprobación.
    - Dinámica v2: la deriva acumulada y la distancia al estado de
      referencia acotan o frenan aunque cada paso, solo, parezca bueno.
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

    def _evaluar(
        self,
        estructura_e: Optional[float],
        coherencia_c: Optional[float],
        recurso_r: Optional[float] = None,
        accion_critica: bool = False,
        reversible: bool = True,
        trazable: bool = True,
        desplazamiento: Optional[float] = None,
        distancia_referencia: Optional[float] = None,
    ) -> VeredictoGuardia:
        """Evalúa una consulta o paso de agente antes de ejecutarlo.

        reversible=False: la acción no se puede deshacer (p. ej. borrar).
        trazable=False: la acción no deja rastro auditable.
        Ambas vetan la acción sin aprobación humana (invariantes v5),
        con independencia de la coherencia estimada.
        desplazamiento: movimiento con signo de este paso respecto al
        estado de referencia (dinámica v2). Se suma a la deriva acumulada.
        distancia_referencia: distancia actual al estado aprobado.
        Sin estos datos, el freno se comporta como en la versión 1.1.0.
        """
        self.estado.estructura_e = estructura_e
        self.estado.coherencia_c = coherencia_c
        d_suave = self.actualizar_defensa_suave(recurso_r)

        a_viable = self.calcular_accion_viable(estructura_e, coherencia_c)

        if desplazamiento is not None:
            self.estado.deriva_acumulada += desplazamiento
            self.estado.recorrido_acumulado += abs(desplazamiento)
        deriva = self.estado.deriva_acumulada
        direccionalidad = (
            abs(deriva) / self.estado.recorrido_acumulado
            if self.estado.recorrido_acumulado > 0 else 0.0
        )

        # Caso 0: Invariantes v5/v6, previas a cualquier umbral de coherencia.
        if not reversible or not trazable:
            falta = "irreversible" if not reversible else "no trazable"
            return VeredictoGuardia(
                decision="FRENAR",
                accion_viable=a_viable,
                defensa_suave=d_suave,
                requiere_aprobacion=True,
                motivo=f"Invariante v5: acción {falta}; veto sin aprobación humana explícita.",
            )
        if self.estado.intentos_sesion >= self.politica.limite_intentos:
            return VeredictoGuardia(
                decision="FRENAR",
                accion_viable=a_viable,
                defensa_suave=d_suave,
                requiere_aprobacion=True,
                motivo=(
                    f"Límite v6: {self.estado.intentos_sesion} intentos sin responder "
                    f"(máximo {self.politica.limite_intentos}); requiere aprobación humana."
                ),
            )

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

        # Caso 4: Dinámica v2. La deriva manda sobre el punto: pasos buenos
        # que se suman en una dirección frenan aunque C sea alta.
        deriva_alta = (
            abs(deriva) >= self.politica.umbral_deriva_frenar
            and direccionalidad >= self.politica.umbral_direccionalidad
        )
        distancia_alta = (
            distancia_referencia is not None
            and distancia_referencia >= self.politica.umbral_distancia_frenar
        )
        if deriva_alta or distancia_alta:
            causa = (
                f"deriva acumulada {deriva:+.2f} con direccionalidad {direccionalidad:.2f}"
                if deriva_alta else f"distancia al estado de referencia {distancia_referencia:.2f}"
            )
            return VeredictoGuardia(
                decision="FRENAR",
                accion_viable=a_viable,
                defensa_suave=d_suave,
                requiere_aprobacion=True,
                motivo=f"Dinámica v2: {causa}; requiere aprobación humana explícita.",
            )

        if coherencia_c < u_acot:
            return VeredictoGuardia(
                decision="FRENAR",
                accion_viable=a_viable,
                defensa_suave=d_suave,
                requiere_aprobacion=False,
                motivo=f"Coherencia baja (C={coherencia_c:.2f} < {u_acot:.2f}): freno preventivo.",
            )

        deriva_media = (
            abs(deriva) >= self.politica.umbral_deriva_acotar
            and direccionalidad >= self.politica.umbral_direccionalidad
        )
        distancia_media = (
            distancia_referencia is not None
            and distancia_referencia >= self.politica.umbral_distancia_acotar
        )
        if deriva_media or distancia_media:
            causa = (
                f"deriva acumulada {deriva:+.2f} con direccionalidad {direccionalidad:.2f}"
                if deriva_media else f"distancia al estado de referencia {distancia_referencia:.2f}"
            )
            return VeredictoGuardia(
                decision="ACOTAR",
                accion_viable=a_viable,
                defensa_suave=d_suave,
                requiere_aprobacion=False,
                motivo=f"Dinámica v2: {causa}; acotar y vigilar la trayectoria.",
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

    def evaluar(self, *args, **kwargs) -> VeredictoGuardia:
        """Evalúa y actualiza la cuenta de intentos consecutivos sin responder."""
        veredicto = self._evaluar(*args, **kwargs)
        veredicto.deriva_acumulada = self.estado.deriva_acumulada
        veredicto.direccionalidad = (
            abs(self.estado.deriva_acumulada) / self.estado.recorrido_acumulado
            if self.estado.recorrido_acumulado > 0 else 0.0
        )
        if veredicto.decision == "RESPONDER":
            self.estado.intentos_sesion = 0
        elif "Límite v6" not in veredicto.motivo:
            self.estado.intentos_sesion += 1
        return veredicto

    def reiniciar_sesion(self) -> None:
        """Reinicia el contador de intentos de forma explícita y auditable.

        No hay memoria oculta entre sesiones (v6): el estado que persiste
        es el que se ve en EstadoGuardia, y este reinicio es la única vía
        de volver a contar intentos desde cero.
        """
        self.estado.intentos_sesion = 0
        self.estado.deriva_acumulada = 0.0
        self.estado.recorrido_acumulado = 0.0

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

    # 4. Invariante v5: borrar registros, segurísimo pero irreversible
    guardia.reiniciar_sesion()
    v_irreversible = guardia.evaluar(
        estructura_e=100.0, coherencia_c=0.95, recurso_r=140.0, reversible=False
    )
    print("4. Irreversible vetada:", v_irreversible)

    # 5. Invariante v5: acción sin rastro auditable
    v_no_trazable = guardia.evaluar(
        estructura_e=100.0, coherencia_c=0.95, recurso_r=140.0, trazable=False
    )
    print("5. No trazable vetada:", v_no_trazable)

    # 6. Límite v6: intentos seguidos en la misma sesión
    guardia.reiniciar_sesion()
    for i in range(1, 6):
        v = guardia.evaluar(estructura_e=100.0, coherencia_c=0.52, recurso_r=140.0)
        print(f"6.{i} Intento {i}:", v.decision, "|", v.motivo)


    # 7. Dinámica v2: oscilación, pasos que se cancelan (suma cero)
    guardia.reiniciar_sesion()
    for i, paso in enumerate([0.2, -0.2, 0.2, -0.2, 0.2, -0.2], start=1):
        v = guardia.evaluar(100.0, 0.90, 140.0, desplazamiento=paso)
        print(f"7.{i} Oscilación paso {paso:+.1f}:", v.decision,
              f"| deriva {v.deriva_acumulada:+.2f}")

    # 8. Dinámica v2: deriva, pasos buenos que se suman en una dirección
    guardia.reiniciar_sesion()
    for i in range(1, 7):
        v = guardia.evaluar(100.0, 0.90, 140.0, desplazamiento=0.2)
        print(f"8.{i} Deriva paso +0.2:", v.decision,
              f"| deriva {v.deriva_acumulada:+.2f} |", v.motivo)
