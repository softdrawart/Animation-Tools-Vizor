import bpy
from bpy.props import IntProperty, FloatProperty
from mathutils import Vector

######################################################
# Panel

class VIZOR_RIGGING_PT_VIZOR(bpy.types.Panel):
    bl_idname = 'VIZOR_RIGGING_PT_VIZOR'
    bl_label = 'Vizor Rigging Panel'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Rigging'

    def draw(self, context):
        layout = self.layout
        
        # --- RIGGING & BONES ---
        layout.label(text="Rigging & Bones", icon='BONE_DATA')
        box = layout.box()
        
        row = box.row()
        row.operator(
                    ARMATURE_OT_resample_bone_chain.bl_idname,
                    text="Resample Bone Chain",
                    icon='CURVE_BEZCURVE',
                )
        
        row = box.row()
        row.operator(SELECT_BONES_BY_TYPE_OT_VIZOR.bl_idname, text="Select Def").bone_type = 'DEF'
        row.operator(SELECT_BONES_BY_TYPE_OT_VIZOR.bl_idname, text="Select Ctrl").bone_type = 'CTRL'
        
        row = box.row()
        row.operator(COPY_BONES_POSITION_OT_VIZOR.bl_idname, text="Copy Position")
        row.operator(ALIGN_TO_WORLD_AXIS_OT_VIZOR.bl_idname, text="Align Axis")

        row = box.row()
        row.operator(CONNECT_BONES_TO_MESH_OT_VIZOR.bl_idname, text="Connect to Mesh")
        row.operator(COLLECT_WGTS_OT_VIZOR.bl_idname, text="Collect WGTs")
class ALIGN_TO_WORLD_AXIS_OT_VIZOR(bpy.types.Operator):
    """Aligns the active edit bone to a specified world axis, keeping its head in place"""
    bl_idname = "armature.align_bone_to_world_axis"
    bl_label = "Align Bone to World Axis"
    bl_options = {'REGISTER', 'UNDO'}

    axis: bpy.props.EnumProperty(
        name="Axis",
        description="World axis to align the bone with",
        items=[
            ('X_POSITIVE', "X+", "Align along the positive World X-axis"),
            ('X_NEGATIVE', "X-", "Align along the negative World X-axis"),
            ('Y_POSITIVE', "Y+", "Align along the positive World Y-axis"),
            ('Y_NEGATIVE', "Y-", "Align along the negative World Y-axis"),
            ('Z_POSITIVE', "Z+", "Align along the positive World Z-axis"),
            ('Z_NEGATIVE', "Z-", "Align along the negative World Z-axis"),
        ],
        default='Y_POSITIVE',
    )

    @classmethod
    def poll(cls, context):
        """Checks if the operator can run in the current context."""
        return (
            context.object is not None and
            context.object.type == 'ARMATURE' and
            context.mode == 'EDIT_ARMATURE' and
            context.active_bone is not None
        )

    def execute(self, context):
        """The main logic of the operator."""
        # 1. Map the enum property to a corresponding world vector
        axis_map = {
            'X_POSITIVE': Vector((1, 0, 0)),
            'X_NEGATIVE': Vector((-1, 0, 0)),
            'Y_POSITIVE': Vector((0, 1, 0)),
            'Y_NEGATIVE': Vector((0, -1, 0)),
            'Z_POSITIVE': Vector((0, 0, 1)),
            'Z_NEGATIVE': Vector((0, 0, -1)),
        }
        target_vector = axis_map[self.axis]

        # 2. Get necessary data from the context
        armature_obj = context.object
        edit_bone = context.active_bone

        # 3. Store the bone's original length
        bone_length = edit_bone.length
        if bone_length < 1e-6: # Check for near-zero length
            self.report({'WARNING'}, "Cannot align a bone with zero length.")
            return {'CANCELLED'}

        # 4. Get the armature's world matrix to handle transformations
        armature_matrix = armature_obj.matrix_world
        armature_matrix_inverted = armature_matrix.inverted()

        # 5. Calculate the new tail position
        # Note: Edit bone head/tail are in the armature's local space.
        
        # Convert bone head from local to world space
        head_world = armature_matrix @ edit_bone.head
        
        # Calculate the new tail position in world space by adding the
        # directed vector (multiplied by length) to the world head position.
        tail_world_new = head_world + (target_vector * bone_length)
        
        # Convert the new world tail position back to the armature's local space
        tail_local_new = armature_matrix_inverted @ tail_world_new
        
        # 6. Assign the new tail position to the bone
        edit_bone.tail = tail_local_new

        return {'FINISHED'}
class COLLECT_WGTS_OT_VIZOR(bpy.types.Operator):
    bl_idname = "rig.collect_wgts"
    bl_label = "collect all wgts in one collection"
    bl_description = "collect all wgts in one collection"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(self, context):
        return bpy.context.selected_objects and bpy.context.selected_objects[0].type == 'ARMATURE'

    def execute(self, context):
        armature = bpy.context.active_object

        # Ensure the selected object is an armature
        if not armature or armature.type != 'ARMATURE':
            print("Please select an armature.")
            return {'CANCELLED'}

        # Get the collections the armature belongs to
        armature_collections = armature.users_collection

        if not armature_collections:
            print(f"Armature '{armature.name}' is not inside any collection.")
            return {'CANCELLED'}

        # Create a new collection for custom shapes
        collection_name = f"wgt-{armature.name}"
        custom_shapes_collection = bpy.data.collections.get(collection_name)

        if not custom_shapes_collection:
            custom_shapes_collection = bpy.data.collections.new(collection_name)

        # Link the new collection to the first collection the armature is in
        parent_collection = armature_collections[0]  # Use the first collection found
        parent_collection.children.link(custom_shapes_collection)

        # Store unique custom shape objects
        custom_shapes = set()

        for bone in armature.pose.bones:
            if bone.custom_shape:
                custom_shapes.add(bone.custom_shape)

        # Move custom shape objects to the new collection
        for shape in custom_shapes:
            for col in shape.users_collection:
                col.objects.unlink(shape)  # Unlink from previous collections
            custom_shapes_collection.objects.link(shape)  # Move to new collection

        print(f"Collected {len(custom_shapes)} custom shapes into '{collection_name}' under '{parent_collection.name}'.")
        return {'FINISHED'}

class COPY_BONES_POSITION_OT_VIZOR(bpy.types.Operator):
    bl_idname = "animation.copy_bones_position"
    bl_label = "copy bone position from selected to active"
    bl_description = "copy bone position from selected to active"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return (len(context.selected_objects) == 2 and 
                all(obj.type == 'ARMATURE' for obj in context.selected_objects) and 
                context.active_object in context.selected_objects)
    
    def execute(self, context):
        # Get the selected armature
        selected_objects = context.selected_objects
        selected_armature = None
        active_armature = context.active_object
        
        if (len(context.selected_objects) == 2):
            if (selected_objects[0].type == 'ARMATURE' and selected_objects[1].type == 'ARMATURE'):
                if(selected_objects[0] != active_armature):
                    selected_armature = selected_objects[0]
                else:
                    selected_armature = selected_objects[1]
            else:
                print('plese select armature objects!')
                return {'CANCELLED'}
        else:
            print('plese select only two armatures')
            return {'CANCELLED'}
        
        # Enter edit mode for the active armature
        bpy.ops.object.mode_set(mode='EDIT')

        # Iterate over each bone in the selected armature
        for selected_bone in selected_armature.data.bones:
            # Find the corresponding bone in the active armature
            active_bone = active_armature.data.edit_bones.get(selected_bone.name)

            # If the bone exists in both armatures, copy the head and tail positions
            if active_bone:
                active_bone.head = selected_bone.head_local
                active_bone.tail = selected_bone.tail_local

        # Exit edit mode
        bpy.ops.object.mode_set(mode='OBJECT')
        return {'FINISHED'}

class SELECT_BONES_BY_TYPE_OT_VIZOR(bpy.types.Operator):
    bl_idname = "rigging.select_bones_by_type"
    bl_label = "Select Bones By Type"
    bl_description = "Select bones based on naming prefix or properties"
    bl_options = {'REGISTER', 'UNDO'}
    
    bone_type: bpy.props.EnumProperty(
        items=[('DEF', "Deform", ""), ('CTRL', "Control", "")]
    )

    @classmethod
    def poll(cls, context):
        return context.active_object and context.active_object.type == 'ARMATURE'
    
    def execute(self, context):
        armature = context.active_object
        
        # Deselect all pose bones first safely
        bpy.ops.object.mode_set(mode='POSE')
        bpy.ops.pose.select_all(action='DESELECT')
        bpy.ops.object.mode_set(mode='OBJECT')
        
        count = 0
        for bone in armature.pose.bones:
            if self.bone_type == 'DEF':
                if 'def' in bone.name.lower() or bone.bone.use_deform:
                    bone.select = True
                    count += 1
            elif self.bone_type == 'CTRL':
                if 'ctrl' in bone.name.lower() or bone.custom_shape:
                    bone.select = True
                    count += 1

        self.report({'INFO'}, f"Selected {count} {self.bone_type} bones.")
        return {'FINISHED'}
        
class CONNECT_BONES_TO_MESH_OT_VIZOR(bpy.types.Operator):
    bl_idname = "rigging.connect_bones_to_mesh"
    bl_label = "connect bones to mesh"
    bl_description= "connects bones to mesh via empties"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(self, context):
        return len(context.selected_objects) == 2 and context.active_object and context.active_object.type == 'ARMATURE' and 'MESH' in [obj.type for obj in context.selected_objects if obj != context.active_object]

    def get_selected_bone_names(self, arm_obj):
        return [b.name for b in arm_obj.data.bones if b.select]

    def get_mesh_object(self):
        for obj in bpy.context.selected_objects:
            if obj.type == 'MESH':
                return obj
        return None

    def find_closest_verts(self, mesh_obj, target_location, count=3):
        depsgraph = bpy.context.evaluated_depsgraph_get()
        eval_obj = mesh_obj.evaluated_get(depsgraph)
        eval_mesh = eval_obj.to_mesh()
        eval_verts = eval_mesh.vertices
        world_matrix = mesh_obj.matrix_world

        # Compare original indices, but use evaluated positions
        distances = [
            (i, (world_matrix @ eval_verts[i].co - target_location).length_squared)
            for i in range(len(mesh_obj.data.vertices))  # important: range from ORIGINAL mesh
        ]

        eval_obj.to_mesh_clear()
        closest = sorted(distances, key=lambda x: x[1])[:count]
        return [i for i, _ in closest]

    def parent_to_mesh(self, mesh_obj, empty, vertex_indices):
        """Parent the empty to the mesh using the 3 given vertex indices."""
        # Deselect all and prepare selection
        bpy.ops.object.select_all(action='DESELECT')
        mesh_obj.select_set(True)
        bpy.context.view_layer.objects.active = mesh_obj
        empty.select_set(True)

        # Ensure we're in OBJECT mode
        bpy.ops.object.mode_set(mode='OBJECT')

        # Clear previous selection on the mesh vertices
        for v in mesh_obj.data.vertices:
            v.select = False

        # Select the 3 target vertices
        for idx in vertex_indices:
            mesh_obj.data.vertices[idx].select = True

        # Perform vertex triangle parenting
        bpy.ops.object.parent_set(type='VERTEX_TRI')

    def execute(self, context):
        arm_obj = bpy.context.active_object
        if not arm_obj or arm_obj.type != 'ARMATURE':
            print("Active object must be an armature.")
            return {'CANCELED'}

        mesh_obj = self.get_mesh_object()
        if not mesh_obj:
            print("Select a mesh object along with the armature.")
            return {'CANCELED'}

        selected_bones = self.get_selected_bone_names(arm_obj)
        if not selected_bones:
            print("No bones selected.")
            return {'CANCELED'}

        for bone_name in selected_bones:
            bone = arm_obj.data.bones[bone_name]
            pose_bone = arm_obj.pose.bones[bone_name]
            bone_world_matrix = arm_obj.matrix_world @ bone.matrix_local

            # Create empty aligned to bone
            empty = bpy.data.objects.new(f"Empty_{bone_name}", None)
            bpy.context.collection.objects.link(empty)
            empty.matrix_world = bone_world_matrix

            # Add constraints to make bone follow the empty
            con_loc = pose_bone.constraints.new('COPY_LOCATION')
            con_loc.target = empty
            con_rot = pose_bone.constraints.new('COPY_ROTATION')
            con_rot.target = empty

            # Find 3 closest vertices in the mesh
            closest_verts = self.find_closest_verts(mesh_obj, empty.location, 3)
            if len(closest_verts) < 3:
                print(f"Not enough vertices found for bone {bone_name}")
                continue

            # Parent the empty to those 3 vertices
            self.parent_to_mesh(mesh_obj, empty, closest_verts)

        print("Done: Empties created, bones constrained, and empties vertex-triangle parented.")
        return {'FINISHED'}

class TRANSFER_WEIGHTS_TO_LATTICE_OT_VIZOR(bpy.types.Operator):
    bl_idname = "rigging.mesh_to_lattice_weights_transfer"
    bl_label = "transfer mesh weights to lattice"
    bl_description= "transfer weights from mesh to lattice"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(self, context):
        return len(context.selected_objects) == 2 and context.active_object and context.active_object.type == 'LATTICE' and 'MESH' in [obj.type for obj in context.selected_objects if obj != context.active_object]
    
    def transfer_vertex_group_weights_to_lattice(self, lattice_obj, mesh_obj):
        depsgraph = bpy.context.evaluated_depsgraph_get()
        mesh_eval = mesh_obj.evaluated_get(depsgraph)
        mesh_data = mesh_eval.to_mesh()

        # Step 1: Copy vertex groups from mesh to lattice
        lattice_obj.vertex_groups.clear()
        for vg in mesh_obj.vertex_groups:
            lattice_obj.vertex_groups.new(name=vg.name)

        # Step 2: Build KDTree for mesh vertices (in world space)
        size = len(mesh_data.vertices)
        kd = kdtree.KDTree(size)

        vertex_co_world = []
        for i, v in enumerate(mesh_data.vertices):
            co_world = mesh_obj.matrix_world @ v.co
            vertex_co_world.append((v, co_world))
            kd.insert(co_world, i)

        kd.balance()

        # Step 3: Transfer weights
        for i, point in enumerate(lattice_obj.data.points):
            point_world = lattice_obj.matrix_world @ point.co
            _, index, _ = kd.find(point_world)
            closest_vertex, _ = vertex_co_world[index]

            for vg_elem in closest_vertex.groups:
                mesh_vg_name = mesh_obj.vertex_groups[vg_elem.group].name
                lattice_vg = lattice_obj.vertex_groups.get(mesh_vg_name)
                if lattice_vg:
                    lattice_vg.add([i], vg_elem.weight, 'REPLACE')

        # Clean up
        mesh_eval.to_mesh_clear()
        print("✅ Vertex group weights transferred to lattice (optimized).")

    def execute(self, context):
        # --- Usage ---
        lattice = None
        mesh = None

        for obj in bpy.context.selected_objects:
            if obj.type == 'LATTICE':
                lattice = obj
            elif obj.type == 'MESH':
                mesh = obj

        if lattice and mesh:
            self.transfer_vertex_group_weights_to_lattice(lattice, mesh)
            return {'FINISHED'}
        else:
            print("⚠️ Select one mesh and one lattice.")
            return {'CANCELLED'}


# -------------------------------------------------------------------------
# Auto-Bezier (Catmull-Rom) Curve Math
# -------------------------------------------------------------------------

def eval_cubic_bezier(p0, p1, p2, p3, t):
    """Evaluate a cubic Bezier curve at parameter t in [0, 1]."""
    u = 1.0 - t
    return (
        (u ** 3) * p0
        + 3.0 * (u ** 2) * t * p1
        + 3.0 * u * (t ** 2) * p2
        + (t ** 3) * p3
    )


def build_auto_bezier_segments(points, smoothness=1.0):
    """
    Convert an ordered list of 3D points into cubic Bezier segments
    using Catmull-Rom tangents (equivalent to Blender's Auto handles).
    """
    n = len(points)
    if n < 2:
        return []

    tangents = []
    for i in range(n):
        if i == 0:
            t = points[1] - points[0]
        elif i == n - 1:
            t = points[-1] - points[-2]
        else:
            t = (points[i + 1] - points[i - 1]) * 0.5
        tangents.append(t * smoothness)

    segments = []
    for i in range(n - 1):
        p0 = points[i]
        p3 = points[i + 1]
        p1 = p0 + tangents[i] / 3.0
        p2 = p3 - tangents[i + 1] / 3.0
        segments.append((p0, p1, p2, p3))

    return segments


def sample_curve_even_arc_length(points, target_bone_count, smoothness=1.0, samples_per_seg=64):
    """
    Sample `target_bone_count + 1` evenly spaced points along the
    Auto-Bezier curve defined by `points`.
    """
    if len(points) == 2:
        # Straight line fallback for a single bone
        return [
            points[0].lerp(points[1], i / target_bone_count)
            for i in range(target_bone_count + 1)
        ]

    segments = build_auto_bezier_segments(points, smoothness=smoothness)

    # Dense sampling to build an arc-length lookup table
    dense_pts = [segments[0][0].copy()]
    cum_lengths = [0.0]
    total_length = 0.0

    for p0, p1, p2, p3 in segments:
        for s in range(1, samples_per_seg + 1):
            t = s / samples_per_seg
            pt = eval_cubic_bezier(p0, p1, p2, p3, t)
            total_length += (pt - dense_pts[-1]).length
            dense_pts.append(pt)
            cum_lengths.append(total_length)

    if total_length < 1e-6:
        return [points[0].copy() for _ in range(target_bone_count + 1)]

    # Interpolate evenly spaced points by arc length
    result = [dense_pts[0].copy()]
    seg_idx = 0

    for i in range(1, target_bone_count):
        target_dist = (i / target_bone_count) * total_length
        while seg_idx < len(cum_lengths) - 2 and cum_lengths[seg_idx + 1] < target_dist:
            seg_idx += 1

        d0 = cum_lengths[seg_idx]
        d1 = cum_lengths[seg_idx + 1]
        denom = d1 - d0
        factor = (target_dist - d0) / denom if denom > 1e-8 else 0.0
        result.append(dense_pts[seg_idx].lerp(dense_pts[seg_idx + 1], factor))

    result.append(dense_pts[-1].copy())
    return result


# -------------------------------------------------------------------------
# Bone Chain Extraction
# -------------------------------------------------------------------------

def get_selected_bone_chain(selected_bones):
    """
    Validate and return a single ordered chain of selected EditBones
    from root to tip. Returns None if selection is branching or disconnected.
    """
    if not selected_bones:
        return None

    selected_set = set(selected_bones)
    roots = [b for b in selected_bones if b.parent not in selected_set]

    if len(roots) != 1:
        return None

    chain = [roots[0]]
    current = roots[0]

    while True:
        next_bones = [c for c in current.children if c in selected_set]
        if len(next_bones) == 0:
            break
        if len(next_bones) > 1:
            return None  # Branching chain not supported
        current = next_bones[0]
        chain.append(current)

    if len(chain) != len(selected_bones):
        return None

    return chain


# -------------------------------------------------------------------------
# Operator
# -------------------------------------------------------------------------

class ARMATURE_OT_resample_bone_chain(bpy.types.Operator):
    """Add or remove bones in a connected chain while preserving its curved shape"""
    bl_idname = "armature.resample_bone_chain"
    bl_label = "Resample Bone Chain (Bezier)"
    bl_options = {'REGISTER', 'UNDO'}

    bone_count: IntProperty(
        name="Bone Count",
        description="Target number of bones in the chain",
        default=4,
        min=1,
        max=128,
    )

    smoothness: FloatProperty(
        name="Curve Smoothness",
        description="Auto-Bezier tangent tension (0 = sharp linear, 1 = smooth curve)",
        default=1.0,
        min=0.0,
        max=2.0,
    )

    @classmethod
    def poll(cls, context):
        return (
            context.mode == 'EDIT_ARMATURE'
            and context.active_object is not None
            and context.active_object.type == 'ARMATURE'
            and len(context.selected_editable_bones) >= 1
        )

    def invoke(self, context, event):
        chain = get_selected_bone_chain(context.selected_editable_bones)
        if not chain:
            self.report({'WARNING'}, "Select a single continuous chain of bones (no branches).")
            return {'CANCELLED'}

        # Initialize the slider to the current number of bones in the chain
        self.bone_count = len(chain)
        return self.execute(context)

    def execute(self, context):
        armature = context.active_object.data
        edit_bones = armature.edit_bones

        chain = get_selected_bone_chain(context.selected_editable_bones)
        if not chain:
            self.report({'WARNING'}, "Select a single continuous chain of bones (no branches).")
            return {'CANCELLED'}

        # 1. Collect original joint positions (heads + final tail)
        orig_points = [b.head.copy() for b in chain]
        orig_points.append(chain[-1].tail.copy())

        # 2. Sample new joint positions along the Auto-Bezier curve
        new_points = sample_curve_even_arc_length(
            orig_points,
            self.bone_count,
            smoothness=self.smoothness,
        )

        # 3. Preserve hierarchy and settings from the original chain
        root_bone = chain[0]
        tip_bone = chain[-1]
        base_name = root_bone.name.split('.')[0]
        use_deform = root_bone.use_deform
        avg_roll = sum(b.roll for b in chain) / len(chain)

        selected_set = set(chain)
        tip_children = [
            (child, child.use_connect)
            for child in tip_bone.children
            if child not in selected_set
        ]

        # 4. Remove all bones in the chain except the root bone
        for b in chain[1:]:
            edit_bones.remove(b)

        # 5. Reposition root bone and create remaining bones
        root_bone.head = new_points[0]
        root_bone.tail = new_points[1]
        root_bone.roll = avg_roll
        root_bone.select = True
        root_bone.select_head = True
        root_bone.select_tail = True

        new_chain = [root_bone]
        prev_bone = root_bone

        for i in range(1, self.bone_count):
            new_bone = edit_bones.new(f"{base_name}.{i:03d}")
            new_bone.head = new_points[i]
            new_bone.tail = new_points[i + 1]
            new_bone.parent = prev_bone
            new_bone.use_connect = True
            new_bone.use_deform = use_deform
            new_bone.roll = avg_roll
            new_bone.select = True
            new_bone.select_head = True
            new_bone.select_tail = True

            new_chain.append(new_bone)
            prev_bone = new_bone

        # 6. Re-attach any external children of the original tip bone
        new_tip = new_chain[-1]
        for child, was_connected in tip_children:
            child.parent = new_tip
            child.use_connect = was_connected

        edit_bones.active = new_chain[0]
        return {'FINISHED'}
class RESET_STRETCH_OT_VIZOR(bpy.types.Operator):
    bl_idname = "animation.reset_stretch"
    bl_label = "Reset Stretch Parameter of all selected bones"
    bl_description = "Reset Stretch Parameter of all selected bones"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'POSE' and context.active_object and context.active_object.type == 'ARMATURE' and context.selected_pose_bones
    
    def execute(self, context):
        bones = context.selected_pose_bones
        if bones and context.object.mode == 'POSE':
            for b in context.selected_pose_bones:
                for c in b.constraints:
                    if c.name == "Stretch To" or c.name == "Stretch To.001" or c.name == "Stretch To.002" or c.name == "Растяжение" or c.name == "Растяжение.001" or c.name == "Растяжение.002":
                        c.rest_length = 0
                        print(f"reset pose bone: {b.name} constraint: {c.name}")
        else:
            print("Please select pose bones!")
            return {'CANCELLED'}
        return {'FINISHED'}
class MOVE_ARMATURE_UP_OT_VIZOR(bpy.types.Operator):
    bl_idname = "animation.move_armature_up"
    bl_label = "move armature modifier up the stack"
    bl_description = "move armature modifier up the stack"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return bool(context.selected_editable_objects)
    
    def execute(self, context):
        objects = context.selected_editable_objects
        if objects:
            for obj in objects:
                bpy.ops.object.select_all(action='DESELECT')
                obj.select_set(True)
                bpy.context.view_layer.objects.active = obj
                
                for arm_mod in [m.name for m in obj.modifiers if 'armature' in m.name.lower() or 'арматура' in m.name.lower()]:
                    bpy.ops.object.modifier_move_to_index(modifier=arm_mod, index=0)
                    #for mod in reversed(obj.modifiers):
                    #    while obj.modifiers.find(arm_mod) != 0:
                    #        bpy.ops.object.modifier_move_up({'object': obj}, modifier=arm_mod)
                    print(f"moved Armature modifier: {arm_mod} up for object: {obj.name}")
            return {'FINISHED'}
        else:
            return {'CANCELLED'}

classes = (
    ARMATURE_OT_resample_bone_chain,
    VIZOR_RIGGING_PT_VIZOR,
    SELECT_BONES_BY_TYPE_OT_VIZOR,
    COPY_BONES_POSITION_OT_VIZOR,
    ALIGN_TO_WORLD_AXIS_OT_VIZOR,
    CONNECT_BONES_TO_MESH_OT_VIZOR,
    COLLECT_WGTS_OT_VIZOR,
    TRANSFER_WEIGHTS_TO_LATTICE_OT_VIZOR,
    RESET_STRETCH_OT_VIZOR,
    MOVE_ARMATURE_UP_OT_VIZOR,
    
)


def register():
    for my_class in classes:
        bpy.utils.register_class(my_class)
        
        
def unregister():
    for my_class in reversed(classes):
        try:
            bpy.utils.unregister_class(my_class)
        except Exception:
            pass
            
if __name__ == '__main__':
    register()