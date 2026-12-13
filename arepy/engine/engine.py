import asyncio
import json
from collections.abc import Callable
from os import PathLike
from pathlib import Path
from types import BuiltinFunctionType, FunctionType, MethodType, ModuleType
from typing import Any, Dict, Optional, Type, TypeVar, cast, overload

from arepy.ecs.world import World
from arepy.engine.audio import AudioDevice
from arepy.engine.input import Input

from ..asset_store import AssetStore
from ..ecs.systems import SystemPipeline
from ..event_manager import EventManager
from ..platform import is_web
from ..profiling import Profiler
from .display import Display, WindowFlag
from .renderer.renderer_2d import Renderer2D
from .renderer.renderer_3d import Renderer3D
from .time import Time

T = TypeVar("T")
_IS_WEB = is_web()


def _resource_name(resource: object) -> str:
    resource_with_name = cast(Any, resource)
    try:
        return resource_with_name.__name__
    except AttributeError:
        return type(resource).__name__


class ArepyEngine:

    def __init__(
        self,
        title: str = "Arepy Engine",
        width: int = 1920 // 3,
        height: int = 1080 // 3,
        max_frame_rate: int = 800,
        fullscreen: bool = False,
        icon_path: Optional[PathLike[str]] = None,
        window_flags: Optional[WindowFlag] = None,
    ):
        from ..container import dependencies

        self.title = title
        self.window_width = width
        self.window_height = height
        self.max_frame_rate = max_frame_rate
        self.fullscreen = fullscreen
        self.icon_path = icon_path
        self.window_flags = window_flags
        self._asset_store = AssetStore()
        self._event_manager = EventManager()
        self.display = dependencies().display_repository
        self.renderer_2d = dependencies().renderer_repository
        self.renderer_3d = dependencies().renderer_3d_repository
        self.input = dependencies().input_repository
        # Backends can keep input edges alive through every pipeline in a frame.
        self._finish_input_frame: Callable[[], None] | None = getattr(
            self.input, "_finish_frame", None
        )
        self.audio_device = dependencies().audio_device_repository
        self._global_resources: Dict[str, Any] = {}
        self._register_global_resource(Display.__name__, self.display)
        self._register_global_resource(Renderer2D.__name__, self.renderer_2d)
        self._register_global_resource(Renderer3D.__name__, self.renderer_3d)
        self._register_global_resource(AssetStore.__name__, self._asset_store)
        self._register_global_resource(Input.__name__, self.input)
        self._register_global_resource(self.__class__.__name__, self)
        self._register_global_resource(AudioDevice.__name__, self.audio_device)
        self._register_global_resource(EventManager.__name__, self._event_manager)
        self.worlds: Dict[str, World] = {}
        self._current_world: World = None  # type: ignore
        self._next_world_to_set: str = None  # type: ignore
        self._exit_requested = False

        self._init_window()
        self._time = Time(self.display.get_time())
        self._register_global_resource(Time.__name__, self._time)
        self.profiler = Profiler(
            reserved=("frame", "present", *(f"pipeline.{p.name}" for p in SystemPipeline))
        )
        self._register_global_resource(Profiler.__name__, self.profiler)

    def _init_window(self) -> None:
        from ..container import dependencies

        self.display.set_window_state(self.window_flags or WindowFlag(0))
        self.display.create_window(self.window_width, self.window_height, self.title)
        self.renderer_2d.set_max_framerate(self.max_frame_rate)
        if self.fullscreen:
            self.display.toggle_fullscreen()
        if self.icon_path:
            self.display.set_window_icon(self.icon_path)
        self.audio_device.init_device()

        self.imgui = dependencies().imgui_module
        imgui_backend_factory = dependencies().imgui_backend_factory
        self.imgui_backend = (
            imgui_backend_factory() if imgui_backend_factory is not None else None
        )
        if self.imgui is not None:
            self._register_global_resource(_resource_name(self.imgui), self.imgui)

    def _register_global_resource(self, class_name: str, resource: object) -> None:
        self._global_resources[class_name] = resource

    @property
    def exit_requested(self) -> bool:
        """Whether the application requested a stop at the next frame boundary."""
        return self._exit_requested

    def request_exit(self) -> None:
        """Finish this frame, then run world and engine shutdown hooks in order."""
        self._exit_requested = True

    def run(self):
        if _IS_WEB:
            task = asyncio.create_task(self.run_async())
            _WEB_TASKS.add(task)
            task.add_done_callback(_WEB_TASKS.discard)
            return task
        try:
            self.on_startup()
            self.__check_and_set_world()
            while not self._exit_requested and not self.display.window_should_close():
                self.__next_frame()
                self.__check_and_set_world()
        finally:
            self.__finish_run()

    async def run_async(self):
        try:
            self.on_startup()
            self.__check_and_set_world()
            while not self._exit_requested and not self.display.window_should_close():
                self.__next_frame()
                self.__check_and_set_world()
                if not self._exit_requested:
                    await _wait_for_next_frame()
        finally:
            self.__finish_run()

    def __finish_run(self) -> None:
        try:
            self.__shutdown_current_world()
        finally:
            self.on_shutdown()

    def __next_frame(self):
        if self.profiler.enabled:
            with self.profiler.scope("frame"):
                self._run_frame()
        else:
            self._run_frame()

    def _run_frame(self):
        self._time.advance(self.display.get_time())
        if not self._current_world:
            self._present()
        else:
            # Process input, update and render.
            self.__input_process()
            self.__update_process()
            self.__render_process()

        if self._finish_input_frame is not None:
            self._finish_input_frame()

    def __check_and_set_world(self):
        if self._next_world_to_set and not self._exit_requested:
            next_world = self.worlds[self._next_world_to_set]
            self._next_world_to_set = None  # type: ignore
            if self._current_world is next_world:
                return
            if self._current_world is not None:
                self._current_world._emit_shutdown()
            self._current_world = next_world
            self._current_world._emit_startup()

    def __shutdown_current_world(self):
        if self._current_world is not None:
            self._current_world._emit_shutdown()
            self._next_world_to_set = None  # type: ignore

    def __input_process(self):
        if self.imgui_backend is not None:
            self.imgui_backend.process_inputs()
        self._current_world._registry.run(pipeline=SystemPipeline.INPUT)

    def __update_process(self):
        current_world = self._current_world
        current_world._advance_frame_services(self._time)
        self.__process_events_before_update()
        current_world._registry.update()
        current_world._registry.run(pipeline=SystemPipeline.UPDATE)
        current_world._advance_fixed(self._time)
        current_world._emit_update()
        self.on_update()
        self.__process_events_after_update()

    def __process_events_before_update(self) -> None:
        self._event_manager.process_events()

    def __process_events_after_update(self) -> None:
        self._event_manager.process_events()

    def __render_process(self):
        # self.renderer_2d.clear(color=Color(245, 245, 245, 255))
        # perform trick
        current_world = self._current_world
        if self.imgui is not None and self.imgui_backend is not None:
            self.imgui.new_frame()
        current_world._registry.run(pipeline=SystemPipeline.RENDER)
        current_world._registry.run(pipeline=SystemPipeline.RENDER_UI)
        current_world._emit_render()
        self.on_render()
        if self.imgui is not None and self.imgui_backend is not None:
            self.imgui.render()
            self.imgui_backend.render(self.imgui.get_draw_data())
        self._present()

    def _present(self) -> None:
        if self.profiler.enabled:
            with self.profiler.scope("present"):
                self.renderer_2d.swap_buffers()
        else:
            self.renderer_2d.swap_buffers()

    def debug_snapshot(self) -> dict[str, object]:
        """Inspect the active world and completed timing samples without advancing."""
        world = self._current_world
        return {
            "schema": "arepy.frame.v1",
            "frame": self._time.frame_count,
            "delta_seconds": self._time.delta_seconds,
            "world": world.debug_snapshot() if world is not None else None,
            "profile": self.profiler.snapshot(),
        }

    def capture_debug(self, path: str | PathLike[str], *, screenshot: bool = False) -> Path:
        """Write JSON and optionally a sibling PNG from the current render target."""
        target = Path(path).with_suffix(".json")
        payload = json.dumps(self.debug_snapshot(), indent=2, allow_nan=False)
        target.parent.mkdir(parents=True, exist_ok=True)
        if screenshot:
            capture = getattr(self.renderer_2d, "capture_screen", None)
            if capture is None:
                raise NotImplementedError("This renderer does not support PNG capture")
            capture(target.with_suffix(".png"))
        target.write_text(payload, encoding="utf-8")
        return target

    def get_asset_store(self) -> AssetStore:
        """Get the asset store."""
        return self._asset_store

    def get_event_manager(self) -> EventManager:
        """Get the event manager."""
        return self._event_manager

    def add_resource(self, resource: object) -> None:
        if not isinstance(resource, object) or isinstance(
            resource, (int, float, str, bool, type(None))
        ):
            raise TypeError("Resource must be a class instance")
        if isinstance(resource, (BuiltinFunctionType, FunctionType, MethodType)):
            raise TypeError("Resource cannot be a function")
        resource_name = _resource_name(resource)
        if resource_name in self._global_resources:
            raise ValueError(f"Resource '{resource_name}' already exists")
        self._global_resources[resource_name] = resource

    @overload
    def get_resource(self, resource_type: Type[T]) -> T: ...

    @overload
    def get_resource(self, resource_type: ModuleType) -> ModuleType: ...

    def get_resource(self, resource_type: Type[T] | ModuleType) -> T | ModuleType:
        """Get a resource by its type.

        Args:
            resource_type: The class type of the resource to retrieve.

        Returns:
            The resource instance.

        Raises:
            KeyError: If the resource is not found.
        """
        resource_name = _resource_name(resource_type)
        if resource_name not in self._global_resources:
            raise KeyError(f"Resource '{resource_name}' not found")
        return self._global_resources[resource_name]

    def create_world(self, name: str) -> World:
        """Add a world to the engine.

        Args:
            name: The name of the world.
        """
        if name in self.worlds:
            raise ValueError(f"World with name {name} already exists")
        world = World(name, global_resources=self._global_resources)
        world.get_registry().profiler = self.profiler
        self.worlds[name] = world
        return world

    def set_current_world(self, name: str) -> None:
        """Set the current world.

        Args:
            name: The name of the world.
        """
        if name not in self.worlds:
            raise ValueError(f"World with name {name} does not exist")
        self._next_world_to_set = name

    def get_current_world(self) -> World:
        """Get the current world.

        Returns:
            The current world.
        """
        return self._current_world

    def remove_world(self, name: str) -> World:
        """Remove a world from the engine.

        (this will not delete the world, just remove it from the engine.)

        Args:
            name: The name of the world.
        """
        if name not in self.worlds:
            raise ValueError(f"World with name {name} does not exist")
        return self.worlds.pop(name)

    # Engine func Events
    def on_startup(self): ...
    def on_update(self): ...
    def on_shutdown(self): ...
    def on_render(self): ...


_WEB_TASKS: set[asyncio.Task[Any]] = set()


async def _wait_for_next_frame() -> None:
    await asyncio.sleep(1.0 / 60.0 if _IS_WEB else 0)
