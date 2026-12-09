# Sesión 6 / Session 6 · Las defensas en la práctica / Defences in practice

Vídeo 6 de la serie = parte 4C del deck [`docs/Adversarial_ML.pptx`](../Adversarial_ML.pptx), diapositivas 57 a 63: cómo se asegura el acceso de un agente LLM a una base de datos, y la demo 7 ([`demo/run_agent_db_demo.py`](../../demo/run_agent_db_demo.py)).

Video 6 of the series = Part 4C of the deck, slides 57 to 63: securing an LLM agent's access to a database, and demo 7.

| | Español | English |
|---|---|---|
| Guía técnica / Technical guide | [Sesion6_Guia_Tecnica_ES.md](Sesion6_Guia_Tecnica_ES.md) | [Session6_Technical_Guide_EN.md](Session6_Technical_Guide_EN.md) |
| Guía de la demo / Demo guide | [Sesion6_Guia_Demos_ES.md](Sesion6_Guia_Demos_ES.md) | [Session6_Demo_Guide_EN.md](Session6_Demo_Guide_EN.md) |
| Guía del presentador / Presenter guide | [Sesion6_Guia_Presentador_ES.md](Sesion6_Guia_Presentador_ES.md) | [Session6_Presenter_Guide_EN.md](Session6_Presenter_Guide_EN.md) |

| Diapositiva / Slide | Guía técnica §/ TG § | Guía de la demo § / DG § | Guía completa / Full guides |
|---|---|---|---|
| 57 | 2 | – | TG §26 |
| 58 | 3 | – | TG §26.1 |
| 59 | 4 | – | TG §26.2, anexo/Appendix B |
| 60 | 5 | 1–5 | TG §26.3, DG §7.0–7.4 |
| 61 | 6 | 6 | TG §26.4, DG §7.5 |
| 62 | 8 | 8 | TG §27 |
| 63 | 9 | – | TG §29 |

Los enlaces al código son permalinks con número de línea, fijados al commit `7f6efdc`. / Code links are line-level permalinks fixed to commit `7f6efdc`.

```bash
uv run python demo/run_agent_db_demo.py
uv run pytest tests/test_agent_db.py -q
```
