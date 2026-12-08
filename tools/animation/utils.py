import bpy
IS_BLENDER_5 = bpy.app.version >= (5, 0, 0)
# Helper function to get all F-Curves from an Action for both older and newer Blender versions
def get_fcurves(action):
	if IS_BLENDER_5:
		fcurves = action.layers[0].strips[0].channelbag(action.slots[0]).fcurves
	else:
		fcurves = action.fcurves
	
	return fcurves

def get_all_fcurves(action):
    if hasattr(action, 'fcurves'):
        return list(action.fcurves)
    
    # Blender 5.0+ Slotted Actions fallback
    fcurves_list = []
    if hasattr(action, 'slots') and hasattr(action, 'layers'):
        for layer in action.layers:
            for strip in layer.strips:
                for slot in action.slots:
                    try:
                        # Attempt to get the channelbag for each slot
                        bag = strip.channelbag(slot)
                        if bag and hasattr(bag, 'fcurves'):
                            fcurves_list.extend(list(bag.fcurves))
                    except Exception:
                        continue
    return fcurves_list

def get_action_groups(action):
    if hasattr(action, 'groups'):
        return list(action.groups)
    
    # Blender 5.0+ Slotted Actions fallback
    groups_list = []
    if hasattr(action, 'slots') and hasattr(action, 'layers'):
        for layer in action.layers:
            for strip in layer.strips:
                for slot in action.slots:
                    try:
                        bag = strip.channelbag(slot)
                        if bag and hasattr(bag, 'groups'):
                            groups_list.extend(list(bag.groups))
                    except Exception:
                        continue
    return groups_list

def find_action_group(action, name):
    if hasattr(action, 'groups'):
        return action.groups.get(name)
    
    # Blender 5.0+ Slotted Actions fallback
    if hasattr(action, 'slots') and hasattr(action, 'layers'):
        for layer in action.layers:
            for strip in layer.strips:
                for slot in action.slots:
                    try:
                        bag = strip.channelbag(slot)
                        if bag and hasattr(bag, 'groups'):
                            group = bag.groups.get(name)
                            if group:
                                return group
                    except Exception:
                        continue
    return None

# Helper function to find a specific F-Curve for both older and newer Blender versions
def find_fcurve(action, data_path, array_index=0):
    if hasattr(action, 'fcurves'):
        return action.fcurves.find(data_path, index=array_index)
    
    # Blender 5.0+ Slotted Actions fallback
    if hasattr(action, 'slots') and hasattr(action, 'layers'):
        for layer in action.layers:
            for strip in layer.strips:
                for slot in action.slots:
                    try:
                        bag = strip.channelbag(slot)
                        if bag and hasattr(bag, 'fcurves'):
                            # Find the F-Curve within the slot's channelbag
                            fc = bag.fcurves.find(data_path, index=array_index)
                            if fc:
                                return fc
                    except Exception:
                        continue
    return None

def remove_fcurve(action, fcurve):
    """Safely removes an F-Curve in Blender 4 (action) and Blender 5 (slotted channelbags)."""
    if hasattr(action, 'fcurves'):
        action.fcurves.remove(fcurve)
        return True
    
    # Blender 5.0+ Slotted Actions fallback
    if hasattr(action, 'slots') and hasattr(action, 'layers'):
        for layer in action.layers:
            for strip in layer.strips:
                for slot in action.slots:
                    try:
                        bag = strip.channelbag(slot)
                        if bag and hasattr(bag, 'fcurves'):
                            if fcurve in list(bag.fcurves):
                                bag.fcurves.remove(fcurve)
                                return True
                    except Exception:
                        continue
    return False