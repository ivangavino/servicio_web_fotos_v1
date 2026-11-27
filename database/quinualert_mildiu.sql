-- QuinuAlert: esquema PostgreSQL/PostGIS para la recepcion de resultados de mildiu.
--
-- Requisitos previos:
--   1. Ejecutar conectado a la base de datos existente de QuinuAlert.
--   2. Deben existir public.propietarios y public.terrenos.
--   3. El usuario ejecutor debe poder crear la extension PostGIS, tipos, tablas e indices.
--
-- El script no crea otra base de datos, no reemplaza terrenos y no elimina datos.

BEGIN;

SELECT pg_advisory_xact_lock(hashtext('quinualert-mildiu-schema-v1'));

CREATE EXTENSION IF NOT EXISTS postgis;

DO $$
DECLARE
    v_geometry_type TEXT;
    v_srid INTEGER;
BEGIN
    IF to_regclass('public.propietarios') IS NULL THEN
        RAISE EXCEPTION 'No existe la tabla preexistente public.propietarios';
    END IF;

    IF to_regclass('public.terrenos') IS NULL THEN
        RAISE EXCEPTION 'No existe la tabla preexistente public.terrenos';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'terrenos'
          AND column_name = 'terreno_id'
          AND data_type = 'bigint'
          AND is_nullable = 'NO'
    ) THEN
        RAISE EXCEPTION 'terrenos.terreno_id debe ser BIGINT NOT NULL';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'terrenos'
          AND column_name = 'propietario_id'
          AND data_type = 'bigint'
          AND is_nullable = 'NO'
    ) THEN
        RAISE EXCEPTION 'terrenos.propietario_id debe ser BIGINT NOT NULL';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'terrenos'
          AND column_name = 'activo'
          AND data_type = 'boolean'
    ) THEN
        RAISE EXCEPTION 'terrenos.activo debe ser BOOLEAN';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'terrenos'
          AND column_name = 'poligono'
          AND udt_name = 'geometry'
          AND is_nullable = 'NO'
    ) THEN
        RAISE EXCEPTION 'terrenos.poligono debe ser una geometria no nula';
    END IF;

    SELECT
        postgis_typmod_type(a.atttypmod),
        postgis_typmod_srid(a.atttypmod)
    INTO v_geometry_type, v_srid
    FROM pg_attribute a
    JOIN pg_class c ON c.oid = a.attrelid
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public'
      AND c.relname = 'terrenos'
      AND a.attname = 'poligono'
      AND NOT a.attisdropped;

    IF upper(v_geometry_type) <> 'POLYGON' OR v_srid <> 4326 THEN
        RAISE EXCEPTION 'terrenos.poligono debe ser geometry(Polygon, 4326)';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint fk
        WHERE fk.contype = 'f'
          AND fk.conrelid = 'public.terrenos'::regclass
          AND fk.confrelid = 'public.propietarios'::regclass
    ) THEN
        RAISE EXCEPTION 'terrenos debe conservar su clave foranea hacia propietarios';
    END IF;
END
$$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_type t
        JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE n.nspname = 'public' AND t.typname = 'mildiu_session_status'
    ) THEN
        CREATE TYPE public.mildiu_session_status AS ENUM (
            'REGISTERED', 'RECEIVING', 'VALIDATING', 'COMPLETED', 'REJECTED', 'EXPIRED'
        );
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_type t
        JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE n.nspname = 'public' AND t.typname = 'mildiu_file_status'
    ) THEN
        CREATE TYPE public.mildiu_file_status AS ENUM (
            'PENDING', 'RECEIVED', 'VALIDATED', 'REJECTED'
        );
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_type t
        JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE n.nspname = 'public' AND t.typname = 'mildiu_classification'
    ) THEN
        CREATE TYPE public.mildiu_classification AS ENUM (
            'HEALTHY', 'MILDEW', 'POSSIBLE_MILDEW', 'DISCARDED'
        );
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_type t
        JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE n.nspname = 'public' AND t.typname = 'mildiu_geo_status'
    ) THEN
        CREATE TYPE public.mildiu_geo_status AS ENUM (
            'INSIDE_PLOT', 'WITHIN_TOLERANCE', 'OUTSIDE_PLOT',
            'INVALID_GEOLOCATION', 'NO_GEOLOCATION'
        );
    END IF;
END
$$;

DO $$
BEGIN
    IF (
        SELECT array_agg(e.enumlabel::text ORDER BY e.enumsortorder)
        FROM pg_enum e
        JOIN pg_type t ON t.oid = e.enumtypid
        JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE n.nspname = 'public' AND t.typname = 'mildiu_session_status'
    ) IS DISTINCT FROM ARRAY[
        'REGISTERED', 'RECEIVING', 'VALIDATING', 'COMPLETED', 'REJECTED', 'EXPIRED'
    ]::text[] THEN
        RAISE EXCEPTION 'El tipo mildiu_session_status tiene valores incompatibles';
    END IF;

    IF (
        SELECT array_agg(e.enumlabel::text ORDER BY e.enumsortorder)
        FROM pg_enum e
        JOIN pg_type t ON t.oid = e.enumtypid
        JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE n.nspname = 'public' AND t.typname = 'mildiu_file_status'
    ) IS DISTINCT FROM ARRAY[
        'PENDING', 'RECEIVED', 'VALIDATED', 'REJECTED'
    ]::text[] THEN
        RAISE EXCEPTION 'El tipo mildiu_file_status tiene valores incompatibles';
    END IF;

    IF (
        SELECT array_agg(e.enumlabel::text ORDER BY e.enumsortorder)
        FROM pg_enum e
        JOIN pg_type t ON t.oid = e.enumtypid
        JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE n.nspname = 'public' AND t.typname = 'mildiu_classification'
    ) IS DISTINCT FROM ARRAY[
        'HEALTHY', 'MILDEW', 'POSSIBLE_MILDEW', 'DISCARDED'
    ]::text[] THEN
        RAISE EXCEPTION 'El tipo mildiu_classification tiene valores incompatibles';
    END IF;

    IF (
        SELECT array_agg(e.enumlabel::text ORDER BY e.enumsortorder)
        FROM pg_enum e
        JOIN pg_type t ON t.oid = e.enumtypid
        JOIN pg_namespace n ON n.oid = t.typnamespace
        WHERE n.nspname = 'public' AND t.typname = 'mildiu_geo_status'
    ) IS DISTINCT FROM ARRAY[
        'INSIDE_PLOT', 'WITHIN_TOLERANCE', 'OUTSIDE_PLOT',
        'INVALID_GEOLOCATION', 'NO_GEOLOCATION'
    ]::text[] THEN
        RAISE EXCEPTION 'El tipo mildiu_geo_status tiene valores incompatibles';
    END IF;
END
$$;

CREATE TABLE IF NOT EXISTS public.mildiu_prototipos (
    prototipo_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    codigo VARCHAR(100) NOT NULL UNIQUE,
    descripcion TEXT NOT NULL,
    activo BOOLEAN NOT NULL DEFAULT true,
    software_version VARCHAR(64),
    registrado_en TIMESTAMPTZ NOT NULL DEFAULT now(),
    actualizado_en TIMESTAMPTZ NOT NULL DEFAULT now(),
    ultima_comunicacion_en TIMESTAMPTZ,
    CONSTRAINT ck_mildiu_prototipos_codigo
        CHECK (btrim(codigo) <> '')
);

CREATE TABLE IF NOT EXISTS public.mildiu_prototipos_credenciales (
    credencial_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    prototipo_id BIGINT NOT NULL
        REFERENCES public.mildiu_prototipos(prototipo_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    key_id VARCHAR(100) NOT NULL UNIQUE,
    secreto_cifrado TEXT NOT NULL,
    activo BOOLEAN NOT NULL DEFAULT true,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT now(),
    expira_en TIMESTAMPTZ,
    revocado_en TIMESTAMPTZ,
    CONSTRAINT ck_mildiu_credenciales_key_id
        CHECK (btrim(key_id) <> ''),
    CONSTRAINT ck_mildiu_credenciales_expiracion
        CHECK (expira_en IS NULL OR expira_en > creado_en),
    CONSTRAINT ck_mildiu_credenciales_revocacion
        CHECK (revocado_en IS NULL OR revocado_en >= creado_en)
);

CREATE TABLE IF NOT EXISTS public.mildiu_prototipos_terrenos (
    autorizacion_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    prototipo_id BIGINT NOT NULL
        REFERENCES public.mildiu_prototipos(prototipo_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    terreno_id BIGINT NOT NULL
        REFERENCES public.terrenos(terreno_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    activo BOOLEAN NOT NULL DEFAULT true,
    autorizado_en TIMESTAMPTZ NOT NULL DEFAULT now(),
    expira_en TIMESTAMPTZ,
    actualizado_en TIMESTAMPTZ NOT NULL DEFAULT now(),
    autorizado_por VARCHAR(255),
    CONSTRAINT uq_mildiu_prototipos_terrenos
        UNIQUE (prototipo_id, terreno_id),
    CONSTRAINT ck_mildiu_autorizacion_expiracion
        CHECK (expira_en IS NULL OR expira_en > autorizado_en)
);

CREATE TABLE IF NOT EXISTS public.mildiu_sesiones (
    sesion_id UUID PRIMARY KEY,
    prototipo_id BIGINT NOT NULL
        REFERENCES public.mildiu_prototipos(prototipo_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    terreno_id BIGINT NOT NULL
        REFERENCES public.terrenos(terreno_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    inicio_en TIMESTAMPTZ NOT NULL,
    fin_en TIMESTAMPTZ NOT NULL,
    duracion_segundos INTEGER NOT NULL,
    distancia_metros DOUBLE PRECISION NOT NULL,
    modelo_version VARCHAR(64) NOT NULL,
    software_version VARCHAR(64) NOT NULL,
    schema_version VARCHAR(32) NOT NULL,
    estado public.mildiu_session_status NOT NULL DEFAULT 'REGISTERED',
    observaciones TEXT,
    manifest_sha256 VARCHAR(64) NOT NULL,
    manifest_json JSONB NOT NULL,
    registrado_en TIMESTAMPTZ NOT NULL DEFAULT now(),
    completado_en TIMESTAMPTZ,
    actualizado_en TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_mildiu_sesiones_intervalo
        CHECK (fin_en >= inicio_en),
    CONSTRAINT ck_mildiu_sesiones_duracion
        CHECK (duracion_segundos >= 0),
    CONSTRAINT ck_mildiu_sesiones_distancia
        CHECK (distancia_metros >= 0),
    CONSTRAINT ck_mildiu_sesiones_manifest_sha256
        CHECK (manifest_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_mildiu_sesiones_manifest_json
        CHECK (jsonb_typeof(manifest_json) = 'object'),
    CONSTRAINT ck_mildiu_sesiones_completado
        CHECK (
            (estado = 'COMPLETED' AND completado_en IS NOT NULL)
            OR estado <> 'COMPLETED'
        )
);

CREATE TABLE IF NOT EXISTS public.mildiu_sesiones_estadisticas (
    sesion_id UUID PRIMARY KEY
        REFERENCES public.mildiu_sesiones(sesion_id)
        ON UPDATE CASCADE ON DELETE CASCADE,
    total_capturadas INTEGER NOT NULL,
    total_procesadas INTEGER NOT NULL,
    total_no_procesadas INTEGER NOT NULL,
    total_validas INTEGER NOT NULL,
    sin_mildiu INTEGER NOT NULL,
    con_mildiu INTEGER NOT NULL,
    posible_mildiu INTEGER NOT NULL,
    descartadas INTEGER NOT NULL,
    georreferenciadas_validas INTEGER NOT NULL,
    sin_georreferenciacion_valida INTEGER NOT NULL,
    CONSTRAINT ck_mildiu_estadisticas_no_negativas CHECK (
        total_capturadas >= 0
        AND total_procesadas >= 0
        AND total_no_procesadas >= 0
        AND total_validas >= 0
        AND sin_mildiu >= 0
        AND con_mildiu >= 0
        AND posible_mildiu >= 0
        AND descartadas >= 0
        AND georreferenciadas_validas >= 0
        AND sin_georreferenciacion_valida >= 0
    ),
    CONSTRAINT ck_mildiu_estadisticas_procesadas_capturadas
        CHECK (total_procesadas <= total_capturadas),
    CONSTRAINT ck_mildiu_estadisticas_no_procesadas
        CHECK (total_no_procesadas = total_capturadas - total_procesadas),
    CONSTRAINT ck_mildiu_estadisticas_procesadas
        CHECK (total_procesadas = total_validas + descartadas),
    CONSTRAINT ck_mildiu_estadisticas_clasificaciones
        CHECK (total_validas = sin_mildiu + con_mildiu + posible_mildiu),
    CONSTRAINT ck_mildiu_estadisticas_georreferenciacion
        CHECK (
            total_validas = georreferenciadas_validas + sin_georreferenciacion_valida
        )
);

CREATE TABLE IF NOT EXISTS public.mildiu_sesiones_archivos (
    archivo_id UUID PRIMARY KEY,
    sesion_id UUID NOT NULL
        REFERENCES public.mildiu_sesiones(sesion_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    nombre_original VARCHAR(255) NOT NULL,
    nombre_almacenado VARCHAR(255),
    ruta_almacenamiento TEXT,
    tipo_producto VARCHAR(64) NOT NULL,
    mime_type VARCHAR(128) NOT NULL,
    tamano_bytes BIGINT NOT NULL,
    sha256 VARCHAR(64) NOT NULL,
    obligatorio BOOLEAN NOT NULL DEFAULT false,
    estado public.mildiu_file_status NOT NULL DEFAULT 'PENDING',
    recibido_en TIMESTAMPTZ,
    validado_en TIMESTAMPTZ,
    metadatos JSONB NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT uq_mildiu_archivos_sesion_nombre
        UNIQUE (sesion_id, nombre_original),
    CONSTRAINT uq_mildiu_archivos_id_sesion
        UNIQUE (archivo_id, sesion_id),
    CONSTRAINT ck_mildiu_archivos_tamano
        CHECK (tamano_bytes >= 0),
    CONSTRAINT ck_mildiu_archivos_sha256
        CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT ck_mildiu_archivos_metadatos
        CHECK (jsonb_typeof(metadatos) = 'object'),
    CONSTRAINT ck_mildiu_archivos_validacion
        CHECK (
            (estado = 'VALIDATED' AND recibido_en IS NOT NULL AND validado_en IS NOT NULL)
            OR estado <> 'VALIDATED'
        )
);

CREATE TABLE IF NOT EXISTS public.mildiu_trayectorias (
    trayectoria_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sesion_id UUID NOT NULL UNIQUE
        REFERENCES public.mildiu_sesiones(sesion_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    geometria geometry(MultiLineString, 4326) NOT NULL,
    distancia_metros DOUBLE PRECISION NOT NULL,
    distancia_dentro_terreno_metros DOUBLE PRECISION NOT NULL,
    distancia_fuera_terreno_metros DOUBLE PRECISION NOT NULL,
    estado_validacion VARCHAR(64) NOT NULL,
    metadatos JSONB NOT NULL DEFAULT '{}'::jsonb,
    registrado_en TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_mildiu_trayectorias_distancias CHECK (
        distancia_metros >= 0
        AND distancia_dentro_terreno_metros >= 0
        AND distancia_fuera_terreno_metros >= 0
        AND distancia_dentro_terreno_metros <= distancia_metros
    ),
    CONSTRAINT ck_mildiu_trayectorias_geometria
        CHECK (NOT ST_IsEmpty(geometria) AND ST_IsValid(geometria)),
    CONSTRAINT ck_mildiu_trayectorias_metadatos
        CHECK (jsonb_typeof(metadatos) = 'object')
);

CREATE TABLE IF NOT EXISTS public.mildiu_detecciones (
    deteccion_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sesion_id UUID NOT NULL
        REFERENCES public.mildiu_sesiones(sesion_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    imagen_uuid UUID NOT NULL,
    capturado_en TIMESTAMPTZ NOT NULL,
    ubicacion geometry(Point, 4326),
    latitud_original DOUBLE PRECISION,
    longitud_original DOUBLE PRECISION,
    clasificacion public.mildiu_classification NOT NULL,
    confianza DOUBLE PRECISION,
    precision_gnss_metros DOUBLE PRECISION,
    estado_gnss VARCHAR(64),
    estado_validacion_geoespacial public.mildiu_geo_status NOT NULL,
    distancia_terreno_metros DOUBLE PRECISION,
    es_representativa BOOLEAN NOT NULL DEFAULT false,
    metadatos JSONB NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT uq_mildiu_detecciones_sesion_imagen
        UNIQUE (sesion_id, imagen_uuid),
    CONSTRAINT uq_mildiu_detecciones_id_sesion
        UNIQUE (deteccion_id, sesion_id),
    CONSTRAINT ck_mildiu_detecciones_confianza
        CHECK (confianza IS NULL OR confianza BETWEEN 0 AND 1),
    CONSTRAINT ck_mildiu_detecciones_precision
        CHECK (precision_gnss_metros IS NULL OR precision_gnss_metros >= 0),
    CONSTRAINT ck_mildiu_detecciones_distancia
        CHECK (distancia_terreno_metros IS NULL OR distancia_terreno_metros >= 0),
    CONSTRAINT ck_mildiu_detecciones_latitud
        CHECK (latitud_original IS NULL OR latitud_original BETWEEN -90 AND 90),
    CONSTRAINT ck_mildiu_detecciones_longitud
        CHECK (longitud_original IS NULL OR longitud_original BETWEEN -180 AND 180),
    CONSTRAINT ck_mildiu_detecciones_coordenadas CHECK (
        (latitud_original IS NULL AND longitud_original IS NULL AND ubicacion IS NULL)
        OR
        (latitud_original IS NOT NULL AND longitud_original IS NOT NULL AND ubicacion IS NOT NULL)
    ),
    CONSTRAINT ck_mildiu_detecciones_metadatos
        CHECK (jsonb_typeof(metadatos) = 'object')
);

CREATE TABLE IF NOT EXISTS public.mildiu_imagenes_representativas (
    imagen_representativa_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sesion_id UUID NOT NULL
        REFERENCES public.mildiu_sesiones(sesion_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    deteccion_id BIGINT NOT NULL,
    archivo_id UUID NOT NULL,
    CONSTRAINT uq_mildiu_imagenes_representativas
        UNIQUE (deteccion_id, archivo_id),
    CONSTRAINT fk_mildiu_representativas_deteccion_sesion
        FOREIGN KEY (deteccion_id, sesion_id)
        REFERENCES public.mildiu_detecciones(deteccion_id, sesion_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_mildiu_representativas_archivo_sesion
        FOREIGN KEY (archivo_id, sesion_id)
        REFERENCES public.mildiu_sesiones_archivos(archivo_id, sesion_id)
        ON UPDATE CASCADE ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS public.mildiu_productos_geoespaciales (
    producto_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sesion_id UUID NOT NULL
        REFERENCES public.mildiu_sesiones(sesion_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    archivo_id UUID NOT NULL UNIQUE,
    tipo_producto VARCHAR(64) NOT NULL,
    sistema_referencia VARCHAR(64) NOT NULL DEFAULT 'EPSG:4326',
    extension_geografica geometry(Polygon, 4326),
    resolucion_espacial DOUBLE PRECISION,
    metodo_generacion VARCHAR(255),
    parametros_generacion JSONB NOT NULL DEFAULT '{}'::jsonb,
    leyenda JSONB NOT NULL DEFAULT '{}'::jsonb,
    generado_en TIMESTAMPTZ,
    metadatos JSONB NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT fk_mildiu_productos_archivo_sesion
        FOREIGN KEY (archivo_id, sesion_id)
        REFERENCES public.mildiu_sesiones_archivos(archivo_id, sesion_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT ck_mildiu_productos_resolucion
        CHECK (resolucion_espacial IS NULL OR resolucion_espacial > 0),
    CONSTRAINT ck_mildiu_productos_extension
        CHECK (
            extension_geografica IS NULL
            OR (NOT ST_IsEmpty(extension_geografica) AND ST_IsValid(extension_geografica))
        ),
    CONSTRAINT ck_mildiu_productos_json CHECK (
        jsonb_typeof(parametros_generacion) = 'object'
        AND jsonb_typeof(leyenda) = 'object'
        AND jsonb_typeof(metadatos) = 'object'
    )
);

CREATE TABLE IF NOT EXISTS public.mildiu_eventos_recepcion (
    evento_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_id UUID NOT NULL,
    prototipo_id BIGINT
        REFERENCES public.mildiu_prototipos(prototipo_id)
        ON UPDATE CASCADE ON DELETE SET NULL,
    sesion_id UUID
        REFERENCES public.mildiu_sesiones(sesion_id)
        ON UPDATE CASCADE ON DELETE SET NULL,
    archivo_id UUID
        REFERENCES public.mildiu_sesiones_archivos(archivo_id)
        ON UPDATE CASCADE ON DELETE SET NULL,
    tipo_evento VARCHAR(64) NOT NULL,
    resultado VARCHAR(32) NOT NULL,
    codigo_error VARCHAR(64),
    registrado_en TIMESTAMPTZ NOT NULL DEFAULT now(),
    metadatos JSONB NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT ck_mildiu_eventos_metadatos
        CHECK (jsonb_typeof(metadatos) = 'object')
);

CREATE INDEX IF NOT EXISTS ix_mildiu_credenciales_prototipo
    ON public.mildiu_prototipos_credenciales(prototipo_id);
CREATE INDEX IF NOT EXISTS ix_mildiu_autorizaciones_terreno
    ON public.mildiu_prototipos_terrenos(terreno_id);
CREATE INDEX IF NOT EXISTS ix_mildiu_sesiones_prototipo
    ON public.mildiu_sesiones(prototipo_id);
CREATE INDEX IF NOT EXISTS ix_mildiu_sesiones_terreno
    ON public.mildiu_sesiones(terreno_id);
CREATE INDEX IF NOT EXISTS ix_mildiu_sesiones_inicio
    ON public.mildiu_sesiones(inicio_en);
CREATE INDEX IF NOT EXISTS ix_mildiu_sesiones_estado
    ON public.mildiu_sesiones(estado);
CREATE INDEX IF NOT EXISTS ix_mildiu_sesiones_terreno_inicio
    ON public.mildiu_sesiones(terreno_id, inicio_en);
CREATE INDEX IF NOT EXISTS ix_mildiu_archivos_sesion
    ON public.mildiu_sesiones_archivos(sesion_id);
CREATE INDEX IF NOT EXISTS ix_mildiu_archivos_estado
    ON public.mildiu_sesiones_archivos(estado);
CREATE INDEX IF NOT EXISTS ix_mildiu_archivos_tipo
    ON public.mildiu_sesiones_archivos(tipo_producto);
CREATE INDEX IF NOT EXISTS ix_mildiu_trayectorias_geometria
    ON public.mildiu_trayectorias USING GIST(geometria);
CREATE INDEX IF NOT EXISTS ix_mildiu_detecciones_sesion
    ON public.mildiu_detecciones(sesion_id);
CREATE INDEX IF NOT EXISTS ix_mildiu_detecciones_clasificacion
    ON public.mildiu_detecciones(clasificacion);
CREATE INDEX IF NOT EXISTS ix_mildiu_detecciones_ubicacion
    ON public.mildiu_detecciones USING GIST(ubicacion);
CREATE INDEX IF NOT EXISTS ix_mildiu_productos_sesion
    ON public.mildiu_productos_geoespaciales(sesion_id);
CREATE INDEX IF NOT EXISTS ix_mildiu_productos_extension
    ON public.mildiu_productos_geoespaciales USING GIST(extension_geografica);
CREATE INDEX IF NOT EXISTS ix_mildiu_eventos_request
    ON public.mildiu_eventos_recepcion(request_id);
CREATE INDEX IF NOT EXISTS ix_mildiu_eventos_sesion
    ON public.mildiu_eventos_recepcion(sesion_id);
CREATE INDEX IF NOT EXISTS ix_mildiu_eventos_registrado
    ON public.mildiu_eventos_recepcion(registrado_en);

CREATE OR REPLACE FUNCTION public.mildiu_actualizar_timestamp()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.actualizado_en := now();
    RETURN NEW;
END
$$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger
        WHERE tgname = 'trg_mildiu_prototipos_actualizado'
          AND tgrelid = 'public.mildiu_prototipos'::regclass
          AND NOT tgisinternal
    ) THEN
        EXECUTE '
            CREATE TRIGGER trg_mildiu_prototipos_actualizado
            BEFORE UPDATE ON public.mildiu_prototipos
            FOR EACH ROW EXECUTE FUNCTION public.mildiu_actualizar_timestamp()';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger
        WHERE tgname = 'trg_mildiu_autorizaciones_actualizado'
          AND tgrelid = 'public.mildiu_prototipos_terrenos'::regclass
          AND NOT tgisinternal
    ) THEN
        EXECUTE '
            CREATE TRIGGER trg_mildiu_autorizaciones_actualizado
            BEFORE UPDATE ON public.mildiu_prototipos_terrenos
            FOR EACH ROW EXECUTE FUNCTION public.mildiu_actualizar_timestamp()';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger
        WHERE tgname = 'trg_mildiu_sesiones_actualizado'
          AND tgrelid = 'public.mildiu_sesiones'::regclass
          AND NOT tgisinternal
    ) THEN
        EXECUTE '
            CREATE TRIGGER trg_mildiu_sesiones_actualizado
            BEFORE UPDATE ON public.mildiu_sesiones
            FOR EACH ROW EXECUTE FUNCTION public.mildiu_actualizar_timestamp()';
    END IF;
END
$$;

COMMENT ON TABLE public.mildiu_sesiones IS
    'Sesiones de monitoreo de mildiu recibidas desde prototipos autorizados.';
COMMENT ON COLUMN public.mildiu_sesiones.terreno_id IS
    'Referencia al terreno agricola preexistente de QuinuAlert.';
COMMENT ON COLUMN public.mildiu_detecciones.ubicacion IS
    'Coordenada original WGS 84; nunca debe sustituirse por una ubicacion artificial.';
COMMENT ON COLUMN public.mildiu_prototipos_credenciales.secreto_cifrado IS
    'Secreto HMAC cifrado por la aplicacion; nunca almacenar texto plano.';

COMMIT;

-- Comprobacion informativa. Debe devolver 11 tablas y SRID 4326.
SELECT
    (SELECT count(*)
     FROM information_schema.tables
     WHERE table_schema = 'public' AND table_name LIKE 'mildiu_%') AS tablas_mildiu,
    postgis_typmod_srid(a.atttypmod) AS terrenos_srid,
    postgis_typmod_type(a.atttypmod) AS terrenos_geometria,
    postgis_version() AS postgis_version
FROM pg_attribute a
JOIN pg_class c ON c.oid = a.attrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname = 'terrenos'
  AND a.attname = 'poligono'
  AND NOT a.attisdropped;
