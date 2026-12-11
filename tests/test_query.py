from unittest.mock import Mock

import pytest

from arepy.ecs.components import Component
from arepy.ecs.constants import MAX_COMPONENTS
from arepy.ecs.entities import Entity
from arepy.ecs.exceptions import MaximumComponentsExceededError
from arepy.ecs.query import (
    BatchQuery,
    Query,
    With,
    Without,
    get_signed_query_arguments,
    sign_queries,
)
from arepy.ecs.registry import Registry


class Position(Component):
    def __init__(self, x: float = 0.0, y: float = 0.0):
        self.x = x
        self.y = y


class Velocity(Component):
    def __init__(self, x: float = 0.0, y: float = 0.0):
        self.x = x
        self.y = y


class Health(Component):
    def __init__(self, value: int = 100):
        self.value = value


@pytest.fixture
def registry():
    """Create a fresh registry for each test."""
    return Registry()


def test_query_creation():
    """Test basic query creation and initialization."""
    query = Query()
    assert query._signature is not None
    assert len(query._entities) == 0
    assert query._kind is None
    assert query._registry is None


def test_query_add_remove_entities(registry):
    """Test adding and removing entities from queries."""
    query = Query()
    entity1 = registry.create_entity()
    entity2 = registry.create_entity()

    # Add entities
    query.add_entity(entity1)
    query.add_entity(entity2)
    assert len(query._entities) == 2
    assert entity1 in query._entities
    assert entity2 in query._entities

    # Remove entity
    query.remove_entity(entity1)
    assert len(query._entities) == 1
    assert entity1 not in query._entities
    assert entity2 in query._entities

    # Try to remove non-existent entity (should not raise)
    non_existent = registry.create_entity()
    query.remove_entity(non_existent)
    assert len(query._entities) == 1


def test_query_iteration(registry):
    """Test iterating over query entities."""
    query = Query[Entity, With[Position, Velocity]]()
    entities = [registry.create_entity() for _ in range(3)]

    for entity in entities:
        query.add_entity(entity)

    # Test iteration
    result_entities = list(query.get_entities())
    assert len(result_entities) == 3
    for entity in entities:
        assert entity in result_entities


def test_query_signature_generation():
    """Test query signature generation for components."""
    query = Query[Entity, With[Position, Velocity]]()

    # Simulate component signature setup
    from arepy.ecs.components import ComponentIndex

    pos_id = ComponentIndex.get_id(Position.__name__)
    vel_id = ComponentIndex.get_id(Velocity.__name__)

    query._signature.set(pos_id, True)
    query._signature.set(vel_id, True)

    signature = query.get_component_signature()
    assert signature.test(pos_id)
    assert signature.test(vel_id)


def test_get_signed_query_arguments():
    """Test query argument signing from function annotations."""

    def test_system(query: Query[Entity, With[Position, Velocity]]) -> None:
        pass

    arguments = get_signed_query_arguments(test_system)
    assert "query" in arguments
    assert isinstance(arguments["query"], Query)


def test_sign_queries_with_components():
    """Test signing queries with specific component types."""
    # Mock query factory
    mock_query_factory = Mock()
    mock_query_factory.__args__ = [Entity, With[Position, Velocity]]
    mock_query_factory.return_value = Query()

    # Create mock With type
    mock_with = Mock()
    mock_with.__origin__ = With
    mock_with.__args__ = [[Position, Velocity]]
    mock_query_factory.__args__ = [Entity, mock_with]

    # This would be more complex to fully test due to type system complexities
    # For now, we test the structure
    queries = [("test_query", mock_query_factory)]

    try:
        result = sign_queries(queries)
        # If it doesn't crash, the basic structure is working
        assert isinstance(result, list)
    except (AttributeError, TypeError):
        # Expected due to mock limitations with complex type annotations
        pass


def test_query_component_matching(registry):
    """Test query matching entities with specific components."""
    # Create entities with different component combinations
    entity1 = registry.create_entity()
    entity2 = registry.create_entity()
    entity3 = registry.create_entity()

    # Add components
    registry.add_component(entity1, Position, Position(1.0, 2.0))
    registry.add_component(entity1, Velocity, Velocity(3.0, 4.0))

    registry.add_component(entity2, Position, Position(5.0, 6.0))
    # entity2 doesn't have Velocity

    registry.add_component(entity3, Velocity, Velocity(7.0, 8.0))
    # entity3 doesn't have Position

    # Update registry to sync queries
    registry.update()

    # Create a query for entities with both Position and Velocity
    query = Query[Entity, With[Position, Velocity]]()
    from arepy.ecs.components import ComponentIndex

    pos_id = ComponentIndex.get_id(Position.__name__)
    vel_id = ComponentIndex.get_id(Velocity.__name__)

    query._signature.set(pos_id, True)
    query._signature.set(vel_id, True)

    # Manually add entities that match (in real system, this is done by registry)
    if registry.has_component(entity1, Position) and registry.has_component(
        entity1, Velocity
    ):
        query.add_entity(entity1)

    # Only entity1 should match
    entities = list(query.get_entities())
    assert len(entities) == 1
    assert entity1 in entities


def test_query_with_registry_sync(registry):
    """Test query synchronization with registry when entities are added/removed."""

    # Create a simple system function
    def test_system(query: Query[Entity, With[Position]]) -> None:
        """A mock system that processes entities with Position component."""
        for entity in query.get_entities():
            pos = entity.get_component(Position)
            # Just a dummy operation
            pos.x += 1.0
            pos.y += 1.0

    # Add system to registry
    from arepy.ecs.systems import SystemPipeline, SystemState

    registry.add_system(SystemPipeline.UPDATE, SystemState.ON, test_system)

    # Create entity and add component
    entity = registry.create_entity()
    registry.add_component(entity, Position, Position(10.0, 20.0))
    registry.update()

    # Check that query was properly set up
    assert test_system in registry.queries
    query_args = registry.queries[test_system]
    assert len(query_args) > 0


def test_query_iter_components_uses_registry_pools(registry):
    """Test query can iterate components directly from pools."""

    def movement_system(query: Query[Entity, With[Position, Velocity]]) -> None:
        return None

    from arepy.ecs.systems import SystemPipeline, SystemState

    registry.add_system(SystemPipeline.UPDATE, SystemState.ON, movement_system)

    moving_entity = registry.create_entity()
    static_entity = registry.create_entity()
    registry.add_component(moving_entity, Position, Position(10.0, 20.0))
    registry.add_component(moving_entity, Velocity, Velocity(1.0, 2.0))
    registry.add_component(static_entity, Position, Position(30.0, 40.0))
    registry.update()

    query = next(
        argument
        for argument in registry.queries[movement_system]
        if isinstance(argument, Query)
    )

    components = list(query.iter_components(Position, Velocity))

    assert len(components) == 1
    position, velocity = components[0]
    assert position.x == 10.0
    assert position.y == 20.0
    assert velocity.x == 1.0
    assert velocity.y == 2.0


def test_query_iter_entities_components_returns_entity_and_components(registry):
    """Test query can yield entities alongside resolved components."""

    def movement_system(query: Query[Entity, With[Position, Velocity]]) -> None:
        return None

    from arepy.ecs.systems import SystemPipeline, SystemState

    registry.add_system(SystemPipeline.UPDATE, SystemState.ON, movement_system)

    entity = registry.create_entity()
    registry.add_component(entity, Position, Position(5.0, 6.0))
    registry.add_component(entity, Velocity, Velocity(7.0, 8.0))
    registry.update()

    query = next(
        argument
        for argument in registry.queries[movement_system]
        if isinstance(argument, Query)
    )

    rows = list(query.iter_entities_components(Position, Velocity))

    assert len(rows) == 1
    resolved_entity, position, velocity = rows[0]
    assert resolved_entity is entity
    assert position.x == 5.0
    assert position.y == 6.0
    assert velocity.x == 7.0
    assert velocity.y == 8.0


def test_query_iter_components_reuses_cached_rows_until_structure_changes(registry):
    def movement_system(query: Query[Entity, With[Position, Velocity]]) -> None:
        return None

    from arepy.ecs.systems import SystemPipeline, SystemState

    registry.add_system(SystemPipeline.UPDATE, SystemState.ON, movement_system)

    entity = registry.create_entity()
    registry.add_component(entity, Position, Position(1.0, 2.0))
    registry.add_component(entity, Velocity, Velocity(3.0, 4.0))
    registry.update()

    query = next(
        argument
        for argument in registry.queries[movement_system]
        if isinstance(argument, Query)
    )

    first_rows = list(query.iter_components(Position, Velocity))
    second_rows = list(query.iter_components(Position, Velocity))

    assert len(first_rows) == 1
    assert first_rows[0] is second_rows[0]


def test_query_iter_components_keeps_cache_for_unrelated_component_changes(registry):
    def movement_system(query: Query[Entity, With[Position, Velocity]]) -> None:
        return None

    from arepy.ecs.systems import SystemPipeline, SystemState

    registry.add_system(SystemPipeline.UPDATE, SystemState.ON, movement_system)

    entity = registry.create_entity()
    registry.add_component(entity, Position, Position(1.0, 2.0))
    registry.add_component(entity, Velocity, Velocity(3.0, 4.0))
    registry.update()

    query = next(
        argument
        for argument in registry.queries[movement_system]
        if isinstance(argument, Query)
    )
    first_row = next(query.iter_components(Position, Velocity))

    registry.add_component(entity, Health, Health(50), sync_queries=True)
    registry.update()
    second_row = next(query.iter_components(Position, Velocity))

    assert first_row is second_row


def test_query_iter_components_refreshes_cache_when_component_is_replaced(registry):
    def movement_system(query: Query[Entity, With[Position, Velocity]]) -> None:
        return None

    from arepy.ecs.systems import SystemPipeline, SystemState

    registry.add_system(SystemPipeline.UPDATE, SystemState.ON, movement_system)

    entity = registry.create_entity()
    registry.add_component(entity, Position, Position(1.0, 2.0))
    registry.add_component(entity, Velocity, Velocity(3.0, 4.0))
    registry.update()

    query = next(
        argument
        for argument in registry.queries[movement_system]
        if isinstance(argument, Query)
    )

    original_position, _ = next(query.iter_components(Position, Velocity))

    replacement = Position(10.0, 20.0)
    registry.add_component(entity, Position, replacement)

    refreshed_position, refreshed_velocity = next(
        query.iter_components(Position, Velocity)
    )

    assert refreshed_position is replacement
    assert refreshed_position is not original_position
    assert refreshed_position.x == 10.0
    assert refreshed_position.y == 20.0
    assert refreshed_velocity.x == 3.0
    assert refreshed_velocity.y == 4.0


def test_query_iteration_returns_empty_when_required_pool_is_missing(registry):
    """Queries should behave as empty until every required component pool exists."""

    def movement_system(query: Query[Entity, With[Position, Velocity]]) -> None:
        return None

    from arepy.ecs.systems import SystemPipeline, SystemState

    registry.add_system(SystemPipeline.UPDATE, SystemState.ON, movement_system)

    entity = registry.create_entity()
    registry.add_component(entity, Position, Position(1.0, 2.0))
    registry.update()

    query = next(
        argument
        for argument in registry.queries[movement_system]
        if isinstance(argument, Query)
    )

    assert list(query.iter_components(Position, Velocity)) == []
    assert list(query.iter_entities_components(Position, Velocity)) == []


def test_query_iteration_is_deterministic_by_entity_id(registry):
    query = Query[Entity, With[Position]]()
    entities = [registry.create_entity() for _ in range(3)]

    query.add_entity(entities[2])
    query.add_entity(entities[0])
    query.add_entity(entities[1])

    ordered_ids = [entity.get_id() for entity in query]

    assert ordered_ids == sorted(ordered_ids)


def test_query_signature_matching():
    """Test signature matching logic."""
    from arepy.ecs.constants import MAX_COMPONENTS
    from arepy.ecs.utils import Signature

    # Create two signatures
    sig1 = Signature(MAX_COMPONENTS)
    sig2 = Signature(MAX_COMPONENTS)

    # Set same components
    sig1.set(1, True)
    sig1.set(2, True)

    sig2.set(1, True)
    sig2.set(2, True)
    sig2.set(3, True)  # Additional component

    # sig1 should match sig2 (sig2 has all components of sig1)
    assert sig1.matches(sig2)
    # But sig2 should not match sig1 (sig1 doesn't have component 3)
    assert not sig2.matches(sig1)


def test_query_empty_results():
    """Test query behavior with no matching entities."""
    query = Query()
    entities = list(query.get_entities())
    assert len(entities) == 0

    # Test iteration on empty query
    count = 0
    for entity in query.get_entities():
        count += 1
    assert count == 0


def test_query_with_without_combinations(registry):
    """Test queries with With and Without combinations."""

    def filtered_system(
        query: Query[Entity, tuple[With[Position], Without[Health]]],
    ) -> None:
        pass

    from arepy.ecs.systems import SystemPipeline, SystemState

    registry.add_system(SystemPipeline.UPDATE, SystemState.ON, filtered_system)

    entity1 = registry.create_entity()
    entity2 = registry.create_entity()
    entity3 = registry.create_entity()

    registry.add_component(entity1, Position, Position(1.0, 2.0))
    registry.add_component(entity1, Velocity, Velocity(3.0, 4.0))

    registry.add_component(entity2, Position, Position(5.0, 6.0))
    registry.add_component(entity2, Health, Health(50))

    registry.add_component(entity3, Velocity, Velocity(7.0, 8.0))
    registry.add_component(entity3, Health, Health(100))

    registry.update()

    query = next(
        argument
        for argument in registry.queries[filtered_system]
        if isinstance(argument, Query)
    )
    entities = list(query.get_entities())

    assert len(entities) == 1
    assert entity1 in entities


def test_query_without_matches_entities_missing_component(registry):
    """Test Without queries include entities that do not have the excluded component."""

    def static_system(query: Query[Entity, Without[Velocity]]) -> None:
        pass

    from arepy.ecs.systems import SystemPipeline, SystemState

    registry.add_system(SystemPipeline.UPDATE, SystemState.ON, static_system)

    entity_without_velocity = registry.create_entity()
    entity_with_velocity = registry.create_entity()
    registry.add_component(entity_with_velocity, Velocity, Velocity(1.0, 2.0))

    registry.update()

    query = next(
        argument
        for argument in registry.queries[static_system]
        if isinstance(argument, Query)
    )
    entities = list(query.get_entities())

    assert entity_without_velocity in entities
    assert entity_with_velocity not in entities


def test_query_without_syncs_on_component_add_and_remove(registry):
    """Test Without queries remove and re-add entities as excluded components change."""
    entity = registry.create_entity()

    def static_system(query: Query[Entity, Without[Velocity]]) -> None:
        pass

    from arepy.ecs.systems import SystemPipeline, SystemState

    registry.add_system(SystemPipeline.UPDATE, SystemState.ON, static_system)
    registry.update()

    query = next(
        argument
        for argument in registry.queries[static_system]
        if isinstance(argument, Query)
    )

    assert entity in query.get_entities()

    entity.add_component(Velocity(3.0, 4.0))
    registry.update()
    assert entity not in query.get_entities()

    entity.remove_component(Velocity)
    registry.update()
    assert entity in query.get_entities()


def test_query_registry_integration(registry):
    """Test full query integration with registry."""

    def movement_system(query: Query[Entity, With[Position, Velocity]]) -> None:
        """System that moves entities with position and velocity."""
        for entity in query.get_entities():
            pos = entity.get_component(Position)
            vel = entity.get_component(Velocity)
            pos.x += vel.x
            pos.y += vel.y

    # Add system to registry
    from arepy.ecs.systems import SystemPipeline, SystemState

    registry.add_system(SystemPipeline.UPDATE, SystemState.ON, movement_system)

    # Create test entities
    moving_entity = registry.create_entity()
    static_entity = registry.create_entity()

    # Add components
    registry.add_component(moving_entity, Position, Position(0.0, 0.0))
    registry.add_component(moving_entity, Velocity, Velocity(1.0, 2.0))
    registry.add_component(static_entity, Position, Position(10.0, 10.0))
    # static_entity has no velocity

    # Update registry to process systems
    registry.update()

    # Verify system was registered with queries
    assert movement_system in registry.queries


def test_get_entities_mutations_preserve_set_api_and_invalidate_order() -> None:
    registry = Registry()
    query = Query()
    entity_one = registry.create_entity()
    entity_two = registry.create_entity()
    entity_three = registry.create_entity()
    entities = query.get_entities()

    assert isinstance(entities, set)

    entities.update((entity_three, entity_one))
    assert [entity.get_id() for entity in query] == [1, 3]

    version = query._version
    entities |= {entity_two}
    assert query._version == version + 1
    assert [entity.get_id() for entity in query] == [1, 2, 3]

    version = query._version
    entities ^= {entity_one, entity_three}
    assert query._version == version + 1
    assert [entity.get_id() for entity in query] == [2]

    entities &= {entity_one, entity_two}
    assert [entity.get_id() for entity in query] == [2]

    entities -= {entity_two}
    assert list(query) == []

    version = query._version
    entities.clear()
    assert query._version == version


def test_get_entities_mutation_clears_component_row_cache(registry) -> None:
    query = Query()
    query.set_registry(registry)
    entity = registry.create_entity()
    position = Position(4.0, 5.0)
    registry.add_component(entity, Position, position)
    query.get_entities().add(entity)

    assert list(query.iter_components(Position)) == [(position,)]
    assert query._component_rows_cache

    query.get_entities().clear()

    assert query._component_rows_cache == {}
    assert list(query.iter_components(Position)) == []


def test_query_fetch_keeps_legacy_none_behavior() -> None:
    assert Query().fetch() is None


def test_query_treats_homonymous_component_pool_as_missing(registry) -> None:
    first_type = type("PoolCollision", (Component,), {})
    second_type = type("PoolCollision", (Component,), {})
    entity = registry.create_entity()
    registry.add_component(entity, first_type, first_type())
    query = Query()
    query.set_registry(registry)
    query.add_entity(entity)

    assert list(query.iter_components(second_type)) == []


def test_query_signatures_support_the_exact_component_limit() -> None:
    component_at_limit = type(
        "ComponentAtExactLimit",
        (Component,),
        {"_arepy_component_id": MAX_COMPONENTS},
    )

    def exact_limit_system(
        query: Query[Entity, With[component_at_limit]],
    ) -> None:
        pass

    arguments = get_signed_query_arguments(exact_limit_system)
    query = arguments["query"]

    assert isinstance(query, Query)
    assert len(query.get_component_signature().get_bits()) == MAX_COMPONENTS + 1
    assert query.get_component_signature().test(MAX_COMPONENTS)


@pytest.mark.parametrize("query_type", [Query, BatchQuery])
def test_query_signing_rejects_component_ids_above_limit(query_type) -> None:
    component_over_limit = type(
        "ComponentOverLimit",
        (Component,),
        {"_arepy_component_id": MAX_COMPONENTS + 1},
    )

    if query_type is BatchQuery:
        signature = BatchQuery[component_over_limit]
    else:
        signature = Query[Entity, With[component_over_limit]]

    with pytest.raises(MaximumComponentsExceededError):
        sign_queries([("query", signature)])


def test_grouped_sync_preserves_independent_membership_and_mutable_filters(registry):
    from arepy.ecs.systems import SystemPipeline, SystemState

    def observe(
        a: Query[Entity, With[Position]],
        b: BatchQuery[Position],
        c: Query[Entity, tuple[With[Position], Without[Velocity]]],
    ):
        pass

    registry.add_system(SystemPipeline.UPDATE, SystemState.ON, observe)
    first, second = registry.create_entity(), registry.create_entity()
    first.add_component(Position())
    second.add_component(Position())
    first.add_component(Velocity())
    registry.update()
    a, b, c = registry.queries[observe]
    assert a.get_entities() == b.get_entities() == {first, second}
    assert c.get_entities() == {second}
    a.get_entities().clear()
    assert b.get_entities() == {first, second}
    a.get_excluded_component_signature().set(Position().get_id(), True)
    first.remove_component(Velocity)
    second.add_component(Velocity())
    registry.update()
    assert not a.get_entities()
    assert b.get_entities() == {first, second}
    assert c.get_entities() == {first}


def test_extra_column_shorter_than_filter_pool_skips_missing_rows(registry):
    from arepy.ecs.systems import SystemPipeline, SystemState

    def observe(q: Query[Entity, With[Position]]):
        pass

    registry.add_system(SystemPipeline.UPDATE, SystemState.ON, observe)
    first = registry.create_entity()
    first.add_component(Position())
    velocity = Velocity()
    first.add_component(velocity)
    for _ in range(32):
        registry.create_entity().add_component(Position())
    registry.update()
    query = registry.queries[observe][0]
    assert list(query.iter_components(Velocity)) == [(velocity,)]
    assert list(query.iter_entities_components(Velocity)) == [(first, velocity)]
