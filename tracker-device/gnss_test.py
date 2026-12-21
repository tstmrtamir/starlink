init()
pos = get_position(20000)
if pos:
    print('FIX:', pos)
else:
    print('no fix yet (GNSS reading OK, needs sky/time for lock)')
print('=== done ===')
