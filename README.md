# eca-guard

Controlador preventivo ligero en Python (sin dependencias externas) para frenar o acotar agentes de IA / LLM antes de que respondan, ejecuten acciones o cambien parámetros críticos. Basado en la tríada **ECA** (Estructura, Coherencia, Acción) y en los motores **Ignición v3 / v4** del **Corpus IGLV**.

## Qué hace

Calcula la viabilidad previa en régimen de Caja Blanca (`A_viable = C * E`) y actualiza una defensa logística suave (`d_t`) para evitar frenazos bruscos o bucles de desgaste:

- **`RESPONDER`**: coherencia alta (`C >= 0.70`) y defensa contenida (`d_t < 0.80`), sin acción crítica.
- **`ACOTAR`**: coherencia intermedia (`0.40 <= C < 0.70`) o defensa alta (`d_t >= 0.80`) por tensión de recurso. Pide contexto o limita la respuesta.
- **`FRENAR`**: coherencia baja (`C < 0.40`), **Cero Absoluto** (`0.0` en `E` o `C`), o acción crítica marcada.
- **`INERCIA_NULA`**: **Estado Nulo** (`None` en `E` o `C`) cuando falta telemetría o el canal está inactivo, sin castigar como fallo destructivo.

- ## Qué no hace

- No verifica la verdad factual ni detecta alucinaciones sin duda previa: un modelo puede inventar un dato y exponerlo con alta seguridad aparente.
- La coherencia `C` estimada desde logprobs mide confianza o fluidez de salida, no coherencia en sentido ECA ni correspondencia con lo real.
- No aprende solo de sus errores ni recuerda fallos previos: los umbrales solo cambian por propuesta y aprobación humana.
- No contrasta fuentes, no revisa contradicciones internas del texto y no infiere por sí solo qué es crítico sin la marca externa `es_accion_critica`.
- Es un freno y una ayuda al piloto, no el piloto.

Límites, alcance y complementos en detalle: Nota técnica complementaria, DOI `10.5281/zenodo.25124599` · https://zenodo.org/records/25124599


## Reglas clave heredadas de Ignición v3 y v4

- **`None` frente a `0.0`**: `None` es inercia sin penalización; `0.0` es anulación activa que colapsa `A_viable` a `0.0`.
- **Bloqueo humano obligatorio (v3)**: ningún cambio crítico de parámetros se aplica solo; exige confirmación explícita (`aprobado_por_humano=True`).
- **Amortiguación logística suave (v4)**: usa la curva logística causal con `theta = 115.0`, `ancho_w = 2.5` y `lambda_amort = 0.30` para suavizar los cambios de defensa `d_t`.

## Uso rápido

```bash
python eca_guard.py
```


## Archivo en Zenodo y documentación complementaria

* **Controlador preventivo (`eca_guard.py`):** DOI `10.5281/zenodo.25121118` · Licencia `CC BY-NC 4.0`
* **Conector para agentes LLM (`ejemplo_agente_llm.py`):** DOI `10.5281/zenodo.25122350` · Licencia `CC BY-NC 4.0`
* **Nota técnica complementaria (alcance, límites y calibración):** DOI `10.5281/zenodo.25124599` · `https://zenodo.org/records/25124599` · Licencia `CC BY 4.0`

Web del proyecto: https://ignaciolopezvillanueva.github.io/eca-guard/
