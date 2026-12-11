import numpy as np
import pytest
from arepy.bundle.components import RigidBody2D, Transform
from arepy.bundle.systems import movement_batch_system, movement_system
from arepy.ecs.registry import Registry
from arepy.ecs.systems import SystemPipeline, SystemState
from arepy.math import Vec2


class Clock:
    def get_delta_time(self):
        return 0.5


def simulate(system):
    registry = Registry()
    registry.resources["Renderer2D"] = Clock()
    registry.add_system(SystemPipeline.PHYSICS, SystemState.ON, system)
    registry.run(SystemPipeline.PHYSICS)
    bodies = []
    for x, y, vx, vy in ((1, 447, -4, 5), (607, 2, 4, -6), (1, 447, -2, 2)):
        entity = registry.create_entity()
        transform = Transform(position=Vec2(x, y))
        body = RigidBody2D(velocity=Vec2(vx, vy))
        entity.add_component(transform)
        entity.add_component(body)
        bodies.append((transform, body))
    registry.update()
    frames = []
    for frame in range(4):
        if frame == 2:
            bodies[0][0].position = Vec2(300, 100)
        registry.run(SystemPipeline.PHYSICS)
        frames.append(
            [
                (t.position.x, t.position.y, b.velocity.x, b.velocity.y)
                for t, b in bodies
            ]
        )
    return frames


def test_packed_motion_matches_scalar_including_edges_and_replacements():
    assert simulate(movement_batch_system) == simulate(movement_system)


def test_native_axis_rejects_invalid_buffers_before_writing():
    native = pytest.importorskip("arepy.arepy_renderer")
    pos = np.array([3.0, 4.0])
    readonly = pos.copy()
    readonly.flags.writeable = False
    for invalid in (pos, np.ones(3), readonly, np.ones(4)[::2]):
        with pytest.raises((ValueError, TypeError)):
            native.advance_axis(pos, invalid, 0.5, 10.0)
        np.testing.assert_array_equal(pos, [3.0, 4.0])
