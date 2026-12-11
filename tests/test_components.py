import gc
import weakref

import pytest

from arepy.ecs.components import (
    Component,
    ComponentIndex,
    ComponentPool,
    watch_vector_attribute,
)


class Position(Component):
    def __init__(self, x: float = 0.0, y: float = 0.0):
        super().__init__()
        self.x = x
        self.y = y


class Velocity(Component):
    def __init__(self, x: float = 0.0, y: float = 0.0):
        super().__init__()
        self.x = x
        self.y = y


def test_component_creation():
    """Test component creation and ID assignment."""
    pos = Position(1.0, 2.0)
    assert pos.x == 1.0
    assert pos.y == 2.0
    assert isinstance(pos.get_id(), int)
    assert pos.get_id() > 0


def test_component_index_uniqueness():
    """Test that different component types get different IDs."""
    pos_id = ComponentIndex.get_id(Position.__name__)
    vel_id = ComponentIndex.get_id(Velocity.__name__)

    assert pos_id != vel_id
    assert isinstance(pos_id, int)
    assert isinstance(vel_id, int)


def test_component_index_consistency():
    """Test that same component type always gets same ID."""
    id1 = ComponentIndex.get_id(Position.__name__)
    id2 = ComponentIndex.get_id(Position.__name__)
    assert id1 == id2


def test_component_pool_creation():
    """Test component pool creation and basic operations."""
    pool = ComponentPool(Position)
    assert pool.is_empty()
    assert len(pool) == 0


def test_component_pool_operations():
    """Test component pool set/get operations."""
    pool = ComponentPool(Position)
    pos = Position(5.0, 10.0)

    # Extend pool to accommodate entity at index 0
    pool.extend([None])

    # Set component
    pool.set(0, pos)
    assert not pool.is_empty()
    assert len(pool) == 1

    # Get component
    retrieved = pool.get(0)
    assert retrieved, "Retrieved component should not be None"
    assert retrieved == pos
    assert retrieved.x == 5.0
    assert retrieved.y == 10.0


def test_component_pool_extend():
    """Test component pool extension."""
    pool = ComponentPool(Position)
    initial_size = len(pool)

    # Extend with None values
    pool.extend([None, None, None])
    assert len(pool) == initial_size + 3


def test_component_pool_resize_with():
    """Test component pool resize with fill function."""
    pool = ComponentPool(Position)

    # Resize with lambda that returns None
    pool.resize_with(5, lambda: None)
    assert len(pool) == 5

    # All elements should be None
    for i in range(len(pool)):
        assert pool.get(i) is None
    assert pool.is_empty()


def test_component_get_id_works_when_subclass_skips_super_init() -> None:
    class ComponentWithoutSuper(Component):
        def __init__(self) -> None:
            self.value = 1

    component = ComponentWithoutSuper()

    assert component.get_id() == ComponentIndex.get_type_id(ComponentWithoutSuper)


def test_vector_watcher_does_not_install_a_read_descriptor() -> None:
    class SelectivelyWatchedComponent(Component):
        pass

    watch_vector_attribute(SelectivelyWatchedComponent, "value")

    assert "value" not in SelectivelyWatchedComponent.__dict__


def test_vector_watcher_does_not_retain_dynamic_component_classes() -> None:
    class DynamicWatchedComponent(Component):
        pass

    watch_vector_attribute(DynamicWatchedComponent, "value")
    component_type_ref = weakref.ref(DynamicWatchedComponent)

    del DynamicWatchedComponent
    gc.collect()

    assert component_type_ref() is None


def test_component_pool_iteration():
    """Test component pool iteration."""
    pool = ComponentPool(Position)
    components = [Position(i, i * 2) for i in range(3)]
    pool.extend(components)  # type: ignore

    # Test iteration
    iterated_components = list(pool)
    assert len(iterated_components) == 3
    for i, comp in enumerate(iterated_components):
        assert comp, "Component should not be None"
        assert comp.x == i, "X coordinate should match index"
        assert comp.y == i * 2, "Y coordinate should be double the index"


def test_component_pool_indexing():
    """Test component pool indexing operations."""
    pool = ComponentPool(Position)
    pos = Position(3.0, 4.0)

    pool.extend([pos])

    # Test getitem
    assert pool[0] == pos

    # Test setitem
    new_pos = Position(7.0, 8.0)
    pool[0] = new_pos
    assert pool[0] == new_pos
    assert pool.get(0) == new_pos


def test_component_pool_contains():
    """Test component pool contains operation."""
    pool = ComponentPool(Position)
    pos = Position(1.0, 1.0)

    pool.extend([pos])
    assert pos in pool

    other_pos = Position(2.0, 2.0)
    assert other_pos not in pool
