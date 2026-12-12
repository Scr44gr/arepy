from ...ecs import Component


class Light2D(Component):
    """Point light in the coordinate space used by the receiving shader."""

    def __init__(
        self,
        x: float,
        y: float,
        radius: float,
        *,
        color: tuple[float, float, float] = (1.0, 1.0, 1.0),
        intensity: float = 1.0,
    ):
        super().__init__()
        self.x, self.y = x, y
        self.radius = radius
        self.color = color
        self.intensity = intensity
        self.enabled = True
