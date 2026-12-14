# eca-guard

Controlador preventivo ligero en Python (sin dependencias externas) para frenar o acotar agentes de IA / LLM antes de que respondan, ejecuten acciones o cambien parámetros críticos. Basado en la tríada **ECA** (Estructura, Coherencia, Acción) y en el Protocolo **Ignición v1–v7** del **Corpus IGLV**. Versión actual: **1.2.0** (14-12-2026).

Un punto no está bien ni mal: se juzga la dinámica. Además de evaluar cada paso, eca-guard suma la **deriva acumulada** de la trayectoria por separatividad aditiva (Ignición v2): pasos buenos que se suman en una dirección acotan y frenan aunque la coherencia de cada paso sea alta. La oscilación, en cambio, se compensa y pasa.

## Qué hace

Calcula la viabilidad previa en régimen de Caja Blanca (`A_viable = C * E`), actualiza una defensa logística suave (`d_t`) para evitar frenazos bruscos y acumula la deriva de los desplazamientos de cada paso respecto al estado de referencia:

- **`RESPONDER`**: coherencia alta (`C >= 0.70`), defensa contenida (`d_t < 0.80`), trayectoria sin deriva y sin acción crítica.
- **`ACOTAR`**: coherencia intermedia (`0.40 <= C < 0.70`), defensa alta por tensión de recurso, deriva acumulada `>= 0.60` en una dirección clara o distancia creciente al estado de referencia. Pide contexto o limita la respuesta.
- **`FRENAR`**: coherencia baja (`C < 0.40`), **Cero Absoluto** (`0.0` en `E` o `C`), acción crítica marcada, acción **irreversible o no trazable** (invariantes v5), deriva acumulada `>= 1.00`, o límite de **3 intentos consecutivos sin responder** superado (v6). En los casos señalados exige aprobación humana explícita.
- **`INERCIA_NULA`**: **Estado Nulo** (`None` en `E` o `C`) cuando falta telemetría o el canal está inactivo, sin castigar como fallo destructivo.

## Qué no hace

- No verifica la verdad factual ni detecta alucinaciones sin duda previa: un modelo puede inventar un dato y exponerlo con alta seguridad aparente. La deriva tampoco detecta la invención segura: detecta trayectorias que se alejan del estado de referencia.
- La coherencia `C` estimada desde logprobs mide confianza o fluidez de salida, no coherencia en sentido ECA ni correspondencia con lo real.
- Los umbrales de deriva (`0.60` y `1.00`), la direccionalidad exigida (`0.70`) y la coherencia de referencia del conector (`0.85`) son preliminares: cada dominio debe fijar los suyos según su coste de error. La calibración realizada verifica que el código se comporta como su regla declara, sin validar los umbrales en producción.
- No aprende solo de sus errores ni recuerda fallos entre sesiones: el estado es explícito y los umbrales solo cambian por propuesta y aprobación humana.
- No contrasta fuentes, no revisa contradicciones internas del texto y no infiere por sí solo qué es crítico, irreversible o trazable sin las marcas externas correspondientes.
- Es un freno y una ayuda al piloto, no el piloto.

Límites, alcance y complementos en detalle: Nota técnica complementaria 1.2.0, DOI `10.5281/zenodo.25183029` · https://zenodo.org/records/25183029

## Alcance del motor e integración (Nota para desarrolladores)

eca-guard es un controlador preventivo ligero y sin dependencias externas, diseñado para actuar como freno de seguridad operativo (circuit breaker) antes de que un agente responda, ejecute acciones críticas o modifique su propia configuración.

## Qué resuelve eca-guard por sí solo (eca_guard.py)

- **Control determinista de viabilidad**: evalúa la relación entre capacidad/estructura (E) y coherencia interna (C) con coste computacional prácticamente nulo.
- **Dinámica y deriva acumulada (v2)**: suma los desplazamientos con signo de cada paso; distingue oscilación (se compensa) de deriva (se suma en una dirección) y vigila la distancia al estado de referencia.
- **Amortiguación de recursos (d_t)**: suaviza la respuesta del sistema ante la caída de recursos disponibles (R), evitando cortes abruptos o comportamientos erráticos.
- **Tolerancia a telemetría ausente**: distingue la falta de medición (`None` -> `INERCIA_NULA`) del colapso operativo (`0.0` -> `FRENAR`), evitando falsos bloqueos.
- **Bloqueo humano obligatorio**: exige confirmación explícita antes de aplicar cambios críticos, ejecutar acciones sensibles o cruzar el umbral de deriva.
- **Veto a lo irreversible o no trazable (v5)** y **límite de intentos consecutivos (v6)**, con estado explícito y sin memoria oculta.

## Qué corresponde calibrar en la integración (ejemplo_agente_llm.py)

El archivo `ejemplo_agente_llm.py` es un conector de referencia para mostrar cómo alimentar el motor con una API estándar. En un entorno de producción, el ingeniero de integración debe adaptar y calibrar los sensores según su arquitectura:

- **Cálculo de coherencia (C)**: el ejemplo utiliza la media de logprobs como demostración básica. Dado que distintos modelos tienen distintas calibraciones de probabilidad (y algunos no exponen logprobs), el equipo integrador debe ajustar este sensor (p. ej., usando percentiles bajos, entropía top-k, heurísticas propias o métricas del framework utilizado).
- **Desplazamiento y estado de referencia**: el ejemplo compara la coherencia de cada paso con una referencia de `0.85`. Cada dominio debe definir su estado aprobado y la escala del desplazamiento según su coste de error.
- **Escala de recursos (E y R) y umbrales (theta, w, lambda)**: deben ajustarse al límite real de contexto, latencia o presupuesto de tokens del modelo desplegado.
- **Verificación factual**: eca-guard regula estabilidad operativa y preventivo-estructural; no sustituye a sistemas de verificación externa (como RAG o validadores de esquemas) para detectar errores de contenido.

## Reglas clave del Protocolo Ignición v1–v7

- **Higiene de medición y límites declarados (v1)**: medir limpio y declarar lo que no se hace.
- **Dinámica (v2)**: deriva acumulada por separatividad aditiva y distancia al estado de referencia. Se juzga la trayectoria, no el punto.
- **`None` frente a `0.0` (v3)**: `None` es inercia sin penalización; `0.0` es anulación activa que colapsa `A_viable` a `0.0`.
- **Bloqueo humano obligatorio (v3)**: ningún cambio crítico de parámetros se aplica solo; exige confirmación explícita (`aprobado_por_humano=True`).
- **Amortiguación logística suave (v4)**: curva logística causal con `theta = 115.0`, `ancho_w = 2.5` y `lambda_amort = 0.30` para suavizar los cambios de defensa `d_t`.
- **Invariantes (v5)**: prioridad de la acción nula y veto a lo irreversible o no trazable sin aprobación humana.
- **Límite de intentos y estado explícito (v6)**: máximo 3 intentos consecutivos sin responder; sin memoria oculta entre sesiones.
- **Parsimonia (v7)**: sin ejes de control adicionales sin justificación empírica.

## Uso rápido

```bash
python eca_guard.py
```

El bloque de prueba incluye los casos de oscilación contra deriva: la oscilación pasa, la deriva acota y frena.

## Archivo en Zenodo y documentación complementaria

* **Controlador preventivo (`eca_guard.py`) 1.2.0:** DOI `10.5281/zenodo.25181499` · https://zenodo.org/records/25181499 · Licencia `CC BY-NC 4.0`
* **Conector para agentes LLM (`ejemplo_agente_llm.py`) 1.2.0:** DOI `10.5281/zenodo.25182563` · https://zenodo.org/records/25182563 · Licencia `CC BY-NC 4.0`
* **Nota técnica complementaria (alcance, límites y complementos) 1.2.0:** DOI `10.5281/zenodo.25183029` · https://zenodo.org/records/25183029 · Licencia `CC BY 4.0`
* **Script de verificación y reproducibilidad (`verificacion_articulo.py`) 1.2.0:** DOI `10.5281/zenodo.25192706` · https://zenodo.org/records/25192706 · Licencia `CC BY-NC 4.0`

Uso comercial en producción del código requiere permiso del autor (CC BY-NC). Probar y testar sin fines comerciales, libre citando al autor.

Web del proyecto: https://ignaciolopezvillanueva.github.io/eca-guard/
