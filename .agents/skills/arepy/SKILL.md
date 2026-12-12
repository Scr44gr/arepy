---
name: arepy
description: Build, debug, and scale Python games with Arepy. Use when organizing scenes, entities, components, ECS systems, or resources, implementing fixed-step physics or rendering, or profiling an Arepy game.
---

# Develop games with Arepy

## Before changing the game

Locate the entry point, world creation code, installed versions, and tests that enforce project structure. Check which package Python loads with `python -c "import arepy; print(arepy.__file__)"`. A sibling checkout may include features unavailable in the pinned release. Preserve public import paths, resource names, and save file compatibility during migrations.

Trace one mechanic from input to presentation. Identify which system writes the state, which query reads it, when changes become visible, and who releases the resources. Use that path to decide where to split the code.

## Organize a growing game

Start with the modules the game needs. For a game with several worlds, this layout separates game rules from engine integration.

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

- Use the composer to create the engine, install shared resources, and choose the initial scene. Let the scene register dependencies and order systems. Extract entity factories, developer tools, and test scenario data as they grow.
- Group data and rules that change together by mechanic. If the repository keeps system entry points in a flat `systems/` directory, keep those adapters small and move calculations into the relevant domain module. A feature-oriented project can keep systems alongside their rules.
- Use `snake_case` for modules and functions and `PascalCase` for types. Include units in names such as `cooldown_seconds` and `speed_px_per_second`. Names like `Health`, `DamageApplied`, `resolve_hits_system`, and `spawn_enemy` distinguish components, events, systems, and factories. Keep persistent IDs stable when display names change.
- Split large `__init__.py` files by responsibility and re-export the original classes. Arepy resolves resources by type name and rejects distinct component types with the same name in one registry. Avoid recreating equivalent types or naming every resource `State`.
- For many systems, keep one ordered sequence of entries containing phase, function, and pause policy. Derive registration and pause lists from it. Identify each entry by its phase and function. Restore each system's previous enabled state on resume. When order matters, call `world.add_system` in sequence and avoid iterating over a set.

## Run and test a mechanic

A query selects entities. Additional typed parameters receive resources. Use a headless world to test the same function the game registers.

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

- Read button presses once per frame and retain commands until consumed. In this version, INPUT runs before UPDATE, followed by zero or more FIXED_UPDATE ticks, update callbacks, RENDER, and RENDER_UI. Make dependencies within each phase explicit.
- Use `Time.delta_seconds` for presentation and `FixedTime.delta_seconds` for synchronous simulation. Set the tick interval with `game.get_resource(Time).fixed_delta_seconds`. Each tick starts by synchronizing structural changes. A component created at the end of one tick can match a query in the next.
- `world.fixed_time.paused` stops automatic ticks only. `step_fixed` advances even while paused and skips events, timers, input, and rendering. Test full-frame integration separately. To reproduce a failure, fix the random seed, command order, and tick count.
- Register cleanup for textures, shaders, audio, and subscriptions with `world.on_shutdown` alongside the code that owns them. Recreate released resources when returning to the same world. Test entering, leaving, and re-entering.
- Use ECS queries for heterogeneous entities. For large homogeneous populations, benchmark `BatchQuery` with changes in component composition. For dense grids, consider a contiguous buffer and a dynamic texture. Release borrowed views when the native batch ends.

## Choose a rendering path

- For ballistic effects, use one `ParticleSystem2D` per texture and tint combination. Emit and advance particles on fixed ticks, draw in RENDER, and monitor `dropped`. After compaction, the same indices in `active` may refer to different particles.
- For a material map, share a contiguous `uint8` array with `PixelBuffer(indexed=True, ...)`. Update the palette when the theme changes. Upload the edited rectangle with `upload((x, y, w, h))`, skip unchanged frames, and call `close()` before destroying the window.
- Share a `Material2D` across draws that use the same shader and uniform values. With `LightBatch2D`, put important lights first, match capacity to the GLSL array, and monitor dropped lights. Express positions, radii, and bounds in the shader's coordinate space. These texture and shader features require the desktop backend.

## Diagnose and measure

Inspect `world.debug_snapshot()` at a frame boundary. Check pending work, missing dependencies, and query matches before changing synchronization. On older versions, use `world.get_registry().debug_snapshot()` if available.

Set `game.profiler.enabled = True`, warm up the scene, and call `game.profiler.reset()`. Compare P50 and P95 in `game.profiler.snapshot()["scopes"]` under the same workload. Measure `present` separately from simulation. To isolate a calculation, use a stable scope name such as `with game.profiler.scope("combat.resolve"):`. Avoid double-counting nested scopes. If the backend supports PNG, call `game.capture_debug("captures/frame", screenshot=True)` from `on_render`. Register custom counters with `world.register_debug_provider` and keep private data out of snapshots.

Run the affected tests and verify the actual scene. For performance changes, also compare gameplay outcomes, event order, and timings with profiling disabled.
