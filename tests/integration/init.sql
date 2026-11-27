CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE propietarios (
    propietario_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre TEXT NOT NULL
);

CREATE TABLE terrenos (
    terreno_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    propietario_id BIGINT NOT NULL REFERENCES propietarios(propietario_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    descripcion TEXT NOT NULL,
    direccion TEXT,
    area DOUBLE PRECISION NOT NULL,
    poligono geometry(Polygon, 4326) NOT NULL,
    activo BOOLEAN NOT NULL DEFAULT true,
    actualizado_en TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT terrenos_poligono_valido CHECK (ST_IsValid(poligono)),
    CONSTRAINT terrenos_poligono_sin_vacio CHECK (NOT ST_IsEmpty(poligono))
);

CREATE INDEX ix_terrenos_poligono_gist ON terrenos USING gist(poligono);

INSERT INTO propietarios(nombre) VALUES ('Propietario de prueba');
INSERT INTO terrenos(propietario_id, descripcion, direccion, area, poligono)
VALUES (
    1,
    'Terreno sintetico de integracion',
    'Solo pruebas',
    1.0,
    ST_GeomFromText(
        'POLYGON((-71.532 -16.400, -71.529 -16.400, -71.529 -16.397, -71.532 -16.397, -71.532 -16.400))',
        4326
    )
);

