# Otea — datos abiertos

Datos que recoge la edición web de **Otea — Tu observatorio del entorno** (capitales de provincia de España):
tiempo de varios modelos, observaciones, avisos, terremotos, incendios, ríos, embalses y más.
Se actualiza cada día con GitHub Actions. Esquema de cada tabla en `datapackage.json` (Frictionless Data).

- `datos/<tabla>/historico/<comunidad>/<ciudad>/<AAAA>.csv.gz`: antes del 2026-10-01, por ciudad y año.
- `datos/<tabla>/diario/<AAAA>/<MM>/<AAAA-MM-DD>.csv.gz`: desde el 2026-10-01, un fichero por día.
- `datos/<tabla>/<tabla>.csv.gz`: tablas sin fecha (lugares, trayectorias, instantáneas).
- Las predicciones (`forecasts`, `forecast_issues`) van en las Releases «predicciones-AAAA-MM» del repositorio,
  y la base SQLite completa en la Release «base».

Instantes en UTC (ISO 8601 con `Z`), unidades del Sistema Internacional, celda vacía si el dato no se conoce.
Licencias y atribución de cada fuente: [LICENCIAS.md](LICENCIAS.md).
