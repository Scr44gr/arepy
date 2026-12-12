---
name: arepy
description: Diseña, implementa, depura y escala juegos Python con Arepy. Úsala al organizar escenas, entidades, componentes, recursos, sistemas ECS, física con paso fijo, renderizado o pruebas de rendimiento en un proyecto Arepy.
---

# Desarrollar juegos con Arepy

## Antes de cambiar el juego

Localiza el punto de entrada, la creación de mundos, las versiones instaladas y las pruebas de estructura. Comprueba qué implementación se importa con `python -c "import arepy; print(arepy.__file__)"`. Un checkout vecino puede tener funciones que la versión fijada todavía no publica. Conserva rutas públicas, nombres de recursos y contratos de partidas guardadas durante una migración.

Traza una mecánica completa desde la entrada hasta la presentación. Anota qué sistema escribe el estado, qué consulta lo lee, cuándo se sincroniza y quién libera sus recursos. Ese recorrido determina dónde separar el código.

## Estructura que puede crecer

Empieza con los módulos que hagan falta. En un juego con varios mundos esta distribución permite separar las reglas de la integración con el motor.

```text
game/
  composer.py
  scenes/island.py
  actors/spawn.py
  combat/components.py
  combat/rules.py
  combat/events.py
  systems/resolve_hits_system.py
  rendering/hit_effects.py
  persistence/save_game.py
  ui/
tests/
  combat/test_hits.py
  scenes/test_island_lifecycle.py
```

- El compositor construye el motor, instala recursos compartidos y elige la escena inicial. La escena registra dependencias y ordena sistemas. Extrae fábricas de entidades, herramientas de desarrollo y datos de escenarios de prueba cuando crezcan.
- Agrupa por mecánica los datos y las reglas que cambian juntos. Si el repositorio ya reserva `systems/` para puntos de entrada planos, deja allí adaptadores cortos y lleva los cálculos al dominio. Un proyecto organizado por funcionalidad también puede mantener los sistemas junto a sus reglas.
- Usa `snake_case` para módulos y funciones, `PascalCase` para tipos, sufijos de unidad como `cooldown_seconds` y `speed_px_per_second`. Ejemplos coherentes son `Health`, `DamageApplied`, `resolve_hits_system` y `spawn_enemy`. Mantén estables los identificadores persistentes aunque cambien los nombres visibles.
- Extrae clases de un `__init__.py` grande por responsabilidad y reexporta las mismas clases. Arepy resuelve recursos por nombre de tipo y rechaza componentes homónimos distintos en un registro. Evita recrear tipos equivalentes o llamar `State` a todos los recursos.
- Para muchos sistemas, mantén una secuencia ordenada de registros con fase, función y política de pausa. Deriva de ella tanto la instalación como las listas de pausa. La clave es el par fase y función. Conserva el estado ON/OFF anterior al reanudar. Si el orden importa, llama a `world.add_system` en secuencia y evita iterar un conjunto.

## Ejecutar y probar una mecánica

Una consulta selecciona entidades. Los parámetros tipados adicionales reciben recursos. Un mundo sin ventana permite probar la misma función que se registra en el juego.

```python
from arepy import FixedTime, SystemPipeline, World
from arepy.ecs import Component, Entity, Query, With

class Lifetime(Component):
    def __init__(self, ticks):
        super().__init__()
        self.ticks = ticks

def age_system(query: Query[Entity, With[Lifetime]], clock: FixedTime):
    for (lifetime,) in query.iter_components(Lifetime):
        lifetime.ticks = max(0, lifetime.ticks - 1)

world = World("test")
life = Lifetime(5)
world.create_entity().with_component(life).build()
world.add_system(SystemPipeline.FIXED_UPDATE, age_system)
world.step_fixed(3)
assert life.ticks == 2 and world.fixed_time.tick == 3
```

- Lee pulsaciones una vez por fotograma y conserva las órdenes hasta consumirlas. En esta versión INPUT precede a UPDATE, luego se ejecutan cero o más ticks FIXED_UPDATE, callbacks de actualización, RENDER y RENDER_UI. Explicita dependencias dentro de cada fase.
- Usa `Time.delta_seconds` para presentación y `FixedTime.delta_seconds` para simulación síncrona. Configura la frecuencia con `game.get_resource(Time).fixed_delta_seconds`. Cada tick sincroniza primero los cambios estructurales. Un componente creado al final del tick puede entrar en la consulta del siguiente.
- `world.fixed_time.paused` solo detiene ticks automáticos. `step_fixed` avanza incluso en pausa y omite eventos, temporizadores, entrada y dibujo. Prueba por separado la integración del fotograma. Para reproducir errores fija la semilla, el orden de órdenes y el número de ticks.
- Registra la liberación de texturas, shaders, audio y suscripciones junto a su propietario mediante `world.on_shutdown`. Si vuelves al mismo mundo, restablece los recursos liberados. Prueba entrar, salir y volver a entrar.
- Para entidades heterogéneas usa consultas ECS. Para grandes poblaciones homogéneas mide `BatchQuery` con cambios de composición. Para cuadrículas densas considera un recurso contiguo y una textura dinámica. No retengas vistas prestadas después de un lote nativo.

## Elegir una ruta de dibujo

- Para efectos balísticos usa un `ParticleSystem2D` por combinación de textura y tinte. Emite y avanza en ticks, dibuja en RENDER y controla los descartes con `dropped`. Una vista de `active` deja de identificar las mismas partículas después de compactar.
- Para un mapa de materiales, comparte la matriz uint8 contigua con `PixelBuffer(indexed=True, ...)`. Carga la paleta al cambiar el tema. Envía el rectángulo de píxeles editado con `upload((x, y, w, h))`, omite fotogramas sin cambios y llama a `close()` antes de destruir la ventana.
- Comparte `Material2D` por combinación de shader y valores. En `LightBatch2D` prioriza las luces relevantes, iguala la capacidad al array GLSL y mide descartes. Usa las coordenadas del shader para posiciones, radios y límites. Estas rutas de textura y shader requieren el backend de escritorio.

## Diagnosticar y medir

Inspecciona `world.debug_snapshot()` en un límite de fotograma. Revisa trabajo pendiente, dependencias ausentes y coincidencias de consultas antes de tocar la sincronización. En versiones anteriores usa `world.get_registry().debug_snapshot()` si está disponible.

Activa `game.profiler.enabled = True`, calienta la escena y llama a `game.profiler.reset()`. Compara P50 y P95 en `game.profiler.snapshot()["scopes"]` con la misma carga. Separa `present` del trabajo de simulación. Para aislar un cálculo usa `with game.profiler.scope("combat.resolve"):` con un nombre estable. No sumes intervalos anidados. Captura desde `on_render` con `game.capture_debug("captures/frame", screenshot=True)` si el backend admite PNG. Añade contadores específicos con `world.register_debug_provider` y evita serializar datos privados.

Antes de entregar, ejecuta las pruebas afectadas y comprueba la escena real. En cambios de rendimiento compara también resultados funcionales, orden de eventos y coste con el profiler apagado.
