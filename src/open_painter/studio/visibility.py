"""What the artist's scene shows, and what it keeps out of sight.

A game file often holds the model several times in one place: the mesh that is textured, its
lower levels of detail, the high-poly model it is baked from and its collision hulls, each kept
in a collection of its own with all but the first hidden. The assistant's tools read that
arrangement here, so a listing says which meshes are the model and a picture shows only them.
"""

from ..geometry.snapshots import resting_world


class Layout:
    """How one view layer arranges the scene's objects into collections and shows them."""

    def __init__(self, view_layer):
        self.view_layer = view_layer
        self.root = view_layer.layer_collection.collection
        self.paths = {}  # collection -> the names of the collections that lead to it
        self.enabled, self.rendered = set(), set()
        self._walk(view_layer.layer_collection, (), True, True)
        self.owners = {}
        for collection in self.paths:  # the tree's order: the scene's own collection first
            for obj in collection.objects:
                self.owners.setdefault(obj, []).append(collection)

    def _walk(self, layer, path, enabled, rendered):
        collection = layer.collection
        if collection != self.root:
            path = (*path, collection.name)
        enabled = enabled and not layer.exclude and not collection.hide_viewport
        rendered = rendered and not layer.exclude and not collection.hide_render
        self.paths.setdefault(collection, path)
        if enabled:
            self.enabled.add(collection)
        if rendered:
            self.rendered.add(collection)
        for child in layer.children:
            self._walk(child, path, enabled, rendered)

    def collection(self, obj):
        """The name of the collection that holds ``obj``; None in the scene's own."""
        for owner in self.owners.get(obj, ()):
            if owner != self.root:
                return owner.name
        return None

    def evaluated(self, obj):
        """Whether Blender keeps ``obj`` current: neither it nor its collection is disabled."""
        return not obj.hide_viewport and any(c in self.enabled for c in self.owners.get(obj, ()))

    def renders(self, obj):
        return not obj.hide_render and any(c in self.rendered for c in self.owners.get(obj, ()))

    def hidden(self, obj):
        """Whether the artist's scene keeps ``obj`` out of the viewport or out of renders."""
        return not (self.evaluated(obj) and self.renders(obj))

    def world(self, obj):
        """Where ``obj`` is, also when the scene hides it and its world matrix was never made."""
        return obj.matrix_world.copy() if self.evaluated(obj) else resting_world(obj)

    def named(self, names):
        """The objects that ``names`` cover: objects by name, and everything in a collection."""
        found = set()
        for obj, owners in self.owners.items():
            if obj.name in names or any(name in names for c in owners for name in self.paths[c]):
                found.add(obj)
        return found

    def known(self, name):
        return any(name == obj.name for obj in self.owners) or any(
            name == collection.name for collection in self.paths if collection != self.root
        )

    def _layer(self, path):
        layer = self.view_layer.layer_collection
        for name in path:
            layer = layer.children[name]
        return layer

    def show(self, objects):
        """Show ``objects`` in the viewport and in renders.

        Returns the collections it showed and a function that puts everything back.
        """
        shown, before = [], []

        def put(owner, name, value):
            if getattr(owner, name) != value:
                before.append((owner, name, getattr(owner, name)))
                setattr(owner, name, value)
                return True
            return False

        for obj in objects:
            if not self.hidden(obj):
                continue
            owners = self.owners.get(obj, ())
            if owners and not any(c in self.enabled and c in self.rendered for c in owners):
                path = self.paths[owners[0]]
                for depth in range(1, len(path) + 1):
                    # Read again at every step: Blender rebuilds the layer tree on an exclude.
                    layer = self._layer(path[:depth])
                    changed = put(layer, "exclude", False)
                    layer = self._layer(path[:depth])
                    changed |= put(layer, "hide_viewport", False)
                    changed |= put(layer.collection, "hide_viewport", False)
                    changed |= put(layer.collection, "hide_render", False)
                    if changed and path[depth - 1] not in shown:
                        shown.append(path[depth - 1])
            put(obj, "hide_viewport", False)
            put(obj, "hide_render", False)
        self.view_layer.update()
        eyes = []
        for obj in objects:
            if obj.name in self.view_layer.objects and obj.hide_get(view_layer=self.view_layer):
                obj.hide_set(False, view_layer=self.view_layer)
                eyes.append(obj)

        def restore():
            for obj in eyes:
                if obj.name in self.view_layer.objects:
                    obj.hide_set(True, view_layer=self.view_layer)
            for owner, name, value in reversed(before):
                setattr(owner, name, value)
            self.view_layer.update()

        return shown, restore
