# QuinuAlert — recepción segura de resultados de mildiu

Servicio FastAPI y cliente Python para transmitir resultados ya procesados por un prototipo Raspberry Pi. La solución se integra con la base PostgreSQL/PostGIS existente: referencia `terrenos.terreno_id` y `terrenos.poligono`, y no crea ni modifica terrenos o propietarios.

## Arquitectura

```mermaid
flowchart LR
    P[Raspberry Pi\nYOLO + GNSS] -->|HTTPS + HMAC\nJSON / multipart| A[FastAPI]
    A --> R[(Redis\nnonce + rate limit)]
    A --> DB[(PostgreSQL + PostGIS)]
    A --> FS[(almacenamiento privado)]
    U[QuinuAlert web / usuario] -->|Bearer/RBAC adapter| A
    P --> Q[(SQLite\ncola persistente)]
```

La Raspberry genera el UUID de sesión, el manifiesto, sus hashes y los productos geoespaciales. La API autentica, autoriza, valida y almacena; nunca ejecuta YOLO ni reconstruye mapas de calor. Las cargas se recuperan a nivel de archivo completo.

## Modelo entidad-relación

```mermaid
erDiagram
    PROPIETARIOS ||--o{ TERRENOS : posee
    TERRENOS ||--o{ MILDIU_PROTOTIPOS_TERRENOS : autoriza
    MILDIU_PROTOTIPOS ||--o{ MILDIU_PROTOTIPOS_TERRENOS : recibe
    MILDIU_PROTOTIPOS ||--o{ MILDIU_PROTOTIPOS_CREDENCIALES : usa
    TERRENOS ||--o{ MILDIU_SESIONES : contiene
    MILDIU_PROTOTIPOS ||--o{ MILDIU_SESIONES : produce
    MILDIU_SESIONES ||--|| MILDIU_SESIONES_ESTADISTICAS : resume
    MILDIU_SESIONES ||--o{ MILDIU_SESIONES_ARCHIVOS : declara
    MILDIU_SESIONES ||--o{ MILDIU_DETECCIONES : registra
    MILDIU_SESIONES ||--o| MILDIU_TRAYECTORIAS : recorre
    MILDIU_SESIONES ||--o{ MILDIU_PRODUCTOS_GEOESPACIALES : genera
```

`TERRENOS` y `PROPIETARIOS` son entidades preexistentes. El archivo `database/quinualert_mildiu.sql` agrega únicamente tablas con prefijo `mildiu_` y usa `BIGINT`, `ON UPDATE CASCADE`, `ON DELETE RESTRICT` al referenciar terrenos.

## Flujo de recepción

1. `POST /api/v1/mildiu/sesiones`: registra el manifiesto de forma idempotente.
2. `GET /api/v1/mildiu/sesiones/{uuid}/estado`: devuelve archivos pendientes.
3. `POST /api/v1/mildiu/sesiones/{uuid}/archivos`: recibe un archivo declarado en multipart.
4. Se verifican tipo real, tamaño y SHA-256 antes del movimiento atómico al almacenamiento final.
5. `POST /api/v1/mildiu/sesiones/{uuid}/finalizar`: bloquea la sesión, valida PostGIS y conteos, y confirma `COMPLETED`.
6. `GET /api/v1/mildiu/sesiones/{uuid}/confirmacion`: única confirmación definitiva para el cliente.

Las sesiones repetidas con el mismo UUID/manifiesto y los archivos repetidos con el mismo contenido son idempotentes. Un contenido distinto produce `SESSION_CONFLICT` o `FILE_CONTENT_CONFLICT`.

## Seguridad HMAC

Cada solicitud de dispositivo envía:

```text
X-Device-ID
X-Key-ID
X-Timestamp
X-Nonce
X-Content-SHA256
X-Signature
X-Signature-Version
```

La cadena firmada es:

```text
signature_version\n
HTTP_METHOD\n
normalized_path\n
sorted_percent_encoded_query\n
device_id\n
key_id\n
unix_timestamp\n
nonce\n
normalized_content_type\n
lowercase_body_sha256
```

Reglas relevantes:

- método en mayúsculas y ruta con percent-encoding RFC 3986;
- query ordenada por pares clave/valor codificados, conservando valores vacíos/repetidos;
- tipo de medio en minúsculas; parámetros ordenados, conservando el valor del boundary;
- SHA-256 de los bytes exactos transmitidos; para multipart incluye boundary y delimitadores;
- firma hexadecimal minúscula y comparación constante;
- ventana temporal inicial de 300 segundos;
- nonce de al menos 128 bits, reservado con `SET NX EX` después de validar la firma;
- Redis falla cerrado con HTTP 503; la idempotencia no sustituye la protección anti-replay;
- secreto HMAC de 256 bits, cifrado con Fernet en la base y mostrado una sola vez.

El vector criptográfico reproducible está en `tests/test_signing.py`.

## Instalación y configuración

Requiere Python 3.11+, PostgreSQL con PostGIS, Redis y la tabla preexistente `terrenos` mostrada en la especificación.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
Copy-Item .env.example .env
python -m app.scripts.generate_secrets
```

Copie los secretos generados a `.env`. Configure `DATABASE_URL` con la conexión central de QuinuAlert y no confirme `.env` al repositorio.

La aplicación acepta exclusivamente URLs SQLAlchemy con el controlador Psycopg 3:

```text
postgresql+psycopg://USUARIO:CONTRASEÑA@SERVIDOR:5432/BASE
```

Codifique caracteres especiales de usuario o contraseña mediante percent-encoding. La conexión fija UTC, `search_path=public`, timeout de conexión y timeout por sentencia; el tamaño del pool se controla con las variables `DATABASE_*` de `.env.example`.

Compruebe PostgreSQL, PostGIS y el contrato de `public.terrenos` sin modificar la base:

```powershell
python -m app.scripts.configure_postgresql
```

Si PostGIS está disponible en el servidor pero aún no fue habilitado en esa base, un administrador puede ejecutar explícitamente:

```powershell
python -m app.scripts.configure_postgresql --install-postgis --confirm-write
```

Revise el archivo SQL, haga un respaldo y ejecútelo conectado a la base existente de QuinuAlert. El script valida `propietarios`, `terrenos`, PostGIS, el tipo `BIGINT` y el polígono `Polygon, 4326` antes de crear el módulo:

```powershell
& 'C:\Program Files\PostgreSQL\18\bin\psql.exe' `
  -h localhost -p 5432 -U postgres -d quinualert `
  -v ON_ERROR_STOP=1 -f database\quinualert_mildiu.sql
```

Después valide el contrato y arranque el servidor:

```powershell
python -m app.scripts.configure_postgresql
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Publique FastAPI detrás del proxy inverso existente con TLS. El proceso escucha HTTP localmente; HTTPS termina en el proxy. No exponga el almacenamiento como directorio estático.

La tarea de mantenimiento es segura por defecto (solo informa). Úsela periódicamente y revise el resultado antes de aplicar expiraciones o marcar archivos ausentes:

```powershell
python -m app.scripts.maintenance
python -m app.scripts.maintenance --apply
```

No elimina archivos ni sesiones completadas.

### Variables principales

| Variable | Valor inicial | Función |
|---|---:|---|
| `MILDIU_TIMESTAMP_TOLERANCE_SECONDS` | 300 | Ventana de reloj |
| `MILDIU_NONCE_TTL_SECONDS` | 720 | Retención anti-replay |
| `MILDIU_MAX_FILE_SIZE_BYTES` | 50 MiB | Límite individual |
| `MILDIU_MAX_SESSION_SIZE_BYTES` | 512 MiB | Límite declarado por sesión |
| `MILDIU_MAX_FILES_PER_SESSION` | 100 | Archivos declarados |
| `MILDIU_RATE_LIMIT` | 120/min | Límite por prototipo |
| `MILDIU_GEOSPATIAL_TOLERANCE_METERS` | 5 | Tolerancia GNSS |
| `MILDIU_GEOSPATIAL_VALIDATION_POLICY` | `WARN` | `WARN` o `REJECT` |
| `MILDIU_DISPLAY_TIMEZONE` | `America/Lima` | Periodos de consulta |

Vea todas las variables en `.env.example`.

## Alta de un prototipo y autorización

Los endpoints administrativos usan temporalmente `Authorization: Bearer $MILDIU_ADMIN_TOKEN`. En la integración final se debe sustituir `require_platform_user` por la dependencia RBAC existente de QuinuAlert.

```bash
curl -X POST https://api.example/api/v1/mildiu/admin/prototipos \
  -H "Authorization: Bearer $MILDIU_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"codigo":"PROT-001","descripcion":"Prototipo de campo","software_version":"1.0.0"}'
```

La respuesta entrega `key_id` y `secret` una sola vez. Para autorizar el terreno ya existente:

```bash
curl -X PUT https://api.example/api/v1/mildiu/admin/prototipos/1/terrenos \
  -H "Authorization: Bearer $MILDIU_ADMIN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"terreno_id":12,"autorizado_por":"usuario-quinu-alert"}'
```

También existen rotación y revocación de credenciales y revocación de terrenos en OpenAPI (`/docs`). El prototipo nunca puede crear, editar o eliminar un terreno.

## Cliente Raspberry Pi

Variables requeridas:

```text
QUINUALERT_URL=https://api.example
QUINUALERT_DEVICE_ID=PROT-001
QUINUALERT_KEY_ID=key-...
QUINUALERT_SECRET=...
QUINUALERT_QUEUE_PATH=/var/lib/quinualert/mildiu_queue.sqlite3
# QUINUALERT_CA_BUNDLE=/etc/ssl/certs/ca-private.pem
```

La validación TLS siempre permanece activa. Para generar y transmitir una sesión sintética:

```powershell
python examples/generate_simulated_session.py .\var\simulada --device-code PROT-001 --terrain-id 12
quinualert-mildiu-client enqueue .\var\simulada
quinualert-mildiu-client sync
quinualert-mildiu-client status
```

Ejecute `sync` mediante systemd timer/servicio o el planificador del prototipo. SQLite usa WAL y recupera pendientes después de reiniciar. Se aplica backoff exponencial con jitter a errores de red, timeouts y HTTP 429/502/503/504, respetando `Retry-After`. 4xx de autenticación, autorización, formato o conflicto quedan como fallos permanentes. Los archivos locales no se borran al cargar un archivo ni al completar una sesión; la retención queda bajo control operativo.

## Validación geoespacial

- Coordenadas WGS 84 en orden `[longitud, latitud]` y rangos válidos.
- `ST_Covers` incluye el límite del polígono.
- `ST_DWithin(...::geography, ...::geography, metros)` y `ST_Distance` aplican la tolerancia en metros.
- Se conservan coordenadas originales y precisión GNSS; no se corrigen ni inventan ubicaciones.
- Las trayectorias discontinuas usan `MultiLineString`; se registran longitudes total/dentro/fuera.
- `WARN` conserva puntos fuera con estado `OUTSIDE_PLOT`; `REJECT` impide completar.
- La extensión de productos se conserva aparte del polígono principal del terreno.

## Consultas

Las consultas de plataforma admiten paginación, estado, prototipo, `terreno_id`, rango y periodos `day`, `week`, `month`. El periodo se decide por `inicio_en` (fecha de adquisición) en `America/Lima`; una sesión que cruza medianoche pertenece al periodo donde inició. El estado por defecto es `COMPLETED`.

Los porcentajes acumulados se calculan como `suma(conteo) / suma(total_validas)`, nunca como promedio de porcentajes. Endpoints disponibles:

```text
GET /api/v1/mildiu/sesiones
GET /api/v1/mildiu/sesiones/{uuid}
GET /api/v1/mildiu/sesiones/{uuid}/estadisticas
GET /api/v1/mildiu/sesiones/{uuid}/trayectoria
GET /api/v1/mildiu/sesiones/{uuid}/detecciones
GET /api/v1/mildiu/sesiones/{uuid}/mapas
GET /api/v1/mildiu/sesiones/{uuid}/imagenes
GET /api/v1/mildiu/archivos/{uuid}
GET /api/v1/mildiu/terrenos/{id}/sesiones
GET /api/v1/mildiu/terrenos/{id}/estadisticas
```

## Pruebas

```powershell
pytest
ruff check .
```

Las pruebas unitarias cubren consistencia estadística, manifiesto de 500 capturas, vector HMAC cliente/servidor y persistencia SQLite. El entorno PostGIS/Redis reproducible se inicia con:

```powershell
docker compose -f docker-compose.test.yml up -d
$env:TEST_DATABASE_URL='postgresql+psycopg://test:test@localhost:55432/quinualert_test'
$env:TEST_REDIS_URL='redis://localhost:56379/0'
pytest -m integration
```

El entorno de prueba crea únicamente sus propios datos sintéticos. Nunca apunte esas pruebas a producción.

## Decisiones y límites conocidos

- El workspace recibido estaba vacío; no fue posible reutilizar el módulo real de usuarios o logging de QuinuAlert. Se dejó un adaptador Bearer claramente delimitado para reemplazar por RBAC y se mantuvo la URL PostgreSQL central.
- Las coordenadas del generador son ilustrativas y deben caer dentro del polígono sintético/real elegido para una prueba integral.
- La validación inicial de PNG/JPEG usa firmas, mientras JSON/KML/KMZ recibe validación estructural y defensas contra XXE, referencias externas, traversal y zip bombs. Un despliegue de alto riesgo debe sumar análisis antimalware asíncrono.
- El backend de almacenamiento local implementa una interfaz aislada por servicio; un futuro adaptador S3 debe preservar escritura temporal, verificación y promoción atómica.
- La métrica de imágenes positivas no es incidencia ni severidad fitopatológica.
- Falta validar en campo la tolerancia de cinco metros, deriva del GNSS, sincronización NTP, tamaño real de productos y política de retención.

## Integración futura

Reemplace el adaptador administrativo por la autorización de usuarios/terrenos ya existente, agregue métricas Prometheus al sistema de observabilidad corporativo, y exponga en el módulo web únicamente sesiones `COMPLETED`. Mantenga mapas por sesión; no combine mapas de calor en el servidor sin un diseño analítico explícito.

