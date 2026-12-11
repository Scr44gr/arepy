from arepy.bundle.components import RigidBody2D, Transform
from arepy.ecs.entities import Entities
from arepy.ecs.query import BatchQuery, Query, With
from arepy.engine.renderer.renderer_2d import Renderer2D

try:
    from arepy.arepy_renderer import advance_axis as _advance_axis
except ImportError:
    import numpy as np

    def _advance_axis(position, velocity, dt, limit):
        position += velocity * dt
        outside = (position < 0) | (position > limit)
        np.negative(velocity, out=velocity, where=outside)
        np.clip(position, 0, limit, out=position)


LIMITS = (640 - 32, 480 - 32)


def movement_system(
    query: Query[Entities, With[Transform, RigidBody2D]],
    renderer: Renderer2D,
):
    delta_time = renderer.get_delta_time()
    for transform, rigidbody in query.iter_components(Transform, RigidBody2D):
        position = transform.position
        velocity = rigidbody.velocity

        position.x += velocity.x * delta_time
        position.y += velocity.y * delta_time

        if position.x < 0:
            position.x = 0
            velocity.x = -velocity.x

        if position.y < 0:
            position.y = 0
            velocity.y = -velocity.y

        if position.x > LIMITS[0]:
            position.x = LIMITS[0]
            velocity.x = -velocity.x

        if position.y > LIMITS[1]:
            position.y = LIMITS[1]
            velocity.y = -velocity.y


def movement_batch_system(
    query: BatchQuery[Transform, RigidBody2D],
    renderer: Renderer2D,
) -> None:
    """Opt-in packed movement for bodies with independent Vec2 instances."""
    dt = renderer.get_delta_time()
    position = query.vec2(Transform, "position")
    velocity = query.vec2(RigidBody2D, "velocity")
    _advance_axis(position.x, velocity.x, dt, LIMITS[0])
    _advance_axis(position.y, velocity.y, dt, LIMITS[1])
