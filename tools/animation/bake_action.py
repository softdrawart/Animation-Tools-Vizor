import bpy
from .utils import *

SPARSE_KEY_TOLERANCE = 0.001


def simplify_samples(samples, tolerance):
    if len(samples) <= 2:
        return samples

    kept = {0, len(samples) - 1}
    ranges = [(0, len(samples) - 1)]

    while ranges:
        start, end = ranges.pop()
        start_frame, start_value = samples[start]
        end_frame, end_value = samples[end]
        max_error = tolerance
        max_index = None

        for index in range(start + 1, end):
            frame, value = samples[index]
            factor = (frame - start_frame) / (end_frame - start_frame)
            expected_value = start_value + (end_value - start_value) * factor
            error = abs(value - expected_value)
            if error > max_error:
                max_error = error
                max_index = index

        if max_index is not None:
            kept.add(max_index)
            ranges.extend(((start, max_index), (max_index, end)))

    return [sample for index, sample in enumerate(samples) if index in kept]


def create_fcurve(action, source_fcurve, obj):
    group_name = source_fcurve.group.name if source_fcurve.group else ""
    data_path = source_fcurve.data_path
    array_index = source_fcurve.array_index

    if hasattr(action, "fcurves"):
        return action.fcurves.new(
            data_path=data_path,
            index=array_index,
            action_group=group_name,
        )

    if not action.slots:
        raise RuntimeError("The destination action has no animation slots.")

    slot = None
    if obj and obj.animation_data:
        animation_data = obj.animation_data
        if animation_data.action == action:
            slot = animation_data.action_slot
        else:
            for track in animation_data.nla_tracks:
                for nla_strip in track.strips:
                    if nla_strip.action == action and hasattr(nla_strip, "action_slot"):
                        slot = nla_strip.action_slot
                        break
                if slot:
                    break
    if slot is None:
        slot = action.slots.active

    fallback_bag = None
    target_bag = None
    for layer in action.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                if bag.fcurves and fallback_bag is None:
                    fallback_bag = bag
                if slot and bag.slot == slot:
                    target_bag = bag
                    break
            if target_bag:
                break
        if target_bag:
            break

    if slot is None and fallback_bag is not None:
        target_bag = fallback_bag

    if target_bag is not None:
        group = target_bag.groups.get(group_name) if group_name else None
        if group_name and group is None:
            group = target_bag.groups.new(name=group_name)
        fcurve = target_bag.fcurves.new(data_path=data_path, index=array_index)
        if group:
            fcurve.group = group
        return fcurve

    if slot is None:
        slot = action.slots.active or action.slots[0]

    if not action.layers:
        action.layers.new(name="Base Layer")
    layer = action.layers[0]
    if not layer.strips:
        layer.strips.new(name="Base Strip", type='KEYFRAME')
    strip = layer.strips[0]
    target_bag = next((bag for bag in strip.channelbags if bag.slot == slot), None)
    if target_bag is None:
        target_bag = strip.channelbags.new(slot)

    group = target_bag.groups.get(group_name) if group_name else None
    if group_name and group is None:
        group = target_bag.groups.new(name=group_name)
    fcurve = target_bag.fcurves.new(data_path=data_path, index=array_index)
    if group:
        fcurve.group = group
    return fcurve


def add_sparse_curve(action, source_fcurve, obj):
    frames = sorted({keyframe.co[0] for keyframe in source_fcurve.keyframe_points})
    if not frames:
        return False

    samples = [(frame, source_fcurve.evaluate(frame)) for frame in frames]
    sparse_samples = simplify_samples(samples, SPARSE_KEY_TOLERANCE)
    fcurve = create_fcurve(action, source_fcurve, obj)

    for frame, value in sparse_samples:
        keyframe = fcurve.keyframe_points.insert(frame, value, options={'FAST'})
        keyframe.interpolation = 'LINEAR'

    fcurve.update()
    return True


def update_action_list(self, context):
    items = []
    obj = context.active_object
    
    if obj and obj.animation_data:
        # Collect actions from NLA tracks
        for track in obj.animation_data.nla_tracks:
            for strip in track.strips:
                if strip.action:
                    items.append((strip.action.name, strip.action.name, ''))
        
        # Also include the currently assigned action if not in NLA
        if obj.animation_data.action:
            act = obj.animation_data.action
            if not any(i[0] == act.name for i in items):
                items.append((act.name, act.name, ''))
                
    # If no actions found, return a dummy item to avoid errors
    if not items:
        return [("None", "None", "")]
        
    return items


class BakeAction_PT(bpy.types.Panel):
    bl_idname = "OBJECT_PT_bake_action"
    bl_label = "Bake Action"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Animation'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout

        # Create the source action list
        row = layout.row()
        row.label(text="Source Action:")
        row.prop(context.scene, "source_action", text="")

        # Create the destination action list
        row = layout.row()
        row.label(text="Destination Action:")
        row.prop(context.scene, "destination_action", text="")
        row = layout.row()
        row.prop(context.scene, "bake_action_add_keys", text="Add Keys")
        row = layout.row()
        row.operator("animation.bake_action", text="Bake Action")

class BakeAction_OT(bpy.types.Operator):
    bl_idname = "animation.bake_action"
    bl_label = "Bake Action"

    def execute(self, context):
        # Get the active object
        obj = context.active_object

        # Avoid KeyError if actions don't exist or 'None' is passed
        if context.scene.source_action not in bpy.data.actions or context.scene.destination_action not in bpy.data.actions:
            self.report({'ERROR'}, "Invalid Source or Destination action.")
            return {'CANCELLED'}

        source_action = bpy.data.actions[context.scene.source_action]
        destination_action = bpy.data.actions[context.scene.destination_action]
        
        # Check if source and destination actions are the same
        if source_action == destination_action or source_action is None or destination_action is None:
            self.report({'ERROR'}, "Please select source and destination actions that are different!")
            return {'CANCELLED'}
        
        # Use our version-agnostic helpers to get f-curves from both actions
        dest_fcurves = get_all_fcurves(destination_action)
        source_fcurves = get_all_fcurves(source_action)
        destination_channels = {
            (fcurve.data_path, fcurve.array_index) for fcurve in dest_fcurves
        }

        # Loop through each f-curve of the selected destination action
        for fcurve in dest_fcurves:
            # Use our version-agnostic helper to find the corresponding f-curve in the source action
            active_fcurve = find_fcurve(source_action, fcurve.data_path, fcurve.array_index)
            
            if not active_fcurve:
                continue
                
            # Loop over each keyframe of the f-curve
            for keyframe in fcurve.keyframe_points:
                # Calculate the offset between the two keyframes
                active_value = active_fcurve.evaluate(keyframe.co[0])
                offset = active_value - keyframe.co[1]
                # Offset the selected action's keyframe parameters
                keyframe.co[1] += offset
                keyframe.handle_left[1] += offset
                keyframe.handle_right[1] += offset
            fcurve.update()

        if context.scene.bake_action_add_keys:
            added_channels = set()
            for fcurve in source_fcurves:
                channel = (fcurve.data_path, fcurve.array_index)
                if channel in destination_channels or channel in added_channels:
                    continue
                if add_sparse_curve(destination_action, fcurve, obj):
                    added_channels.add(channel)

        destination_action.update_tag()

        return {'FINISHED'}

classes = (
            BakeAction_OT,
            BakeAction_PT,
        )

def register():
    bpy.types.Scene.source_action = bpy.props.EnumProperty(
        items=update_action_list, 
        name="Source Action"
    )
    bpy.types.Scene.destination_action = bpy.props.EnumProperty(
        items=update_action_list, 
        name="Destination Action"
    )
    bpy.types.Scene.bake_action_add_keys = bpy.props.BoolProperty(
        name="Add Keys",
        description="Create sparse keys for channels missing from the destination action",
        default=False,
    )
    for cls in classes:
        bpy.utils.register_class(cls)
    
def unregister():
    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
    try:
        del bpy.types.Scene.source_action
        del bpy.types.Scene.destination_action
        del bpy.types.Scene.bake_action_add_keys
    except AttributeError:
        pass
        
    

if __name__ == "__main__":
    register()