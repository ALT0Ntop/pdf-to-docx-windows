"""Conservative, bounded protection against loss of raster page content."""
import math

class UnsafeRasterGeometry(ValueError): pass
MAX_VISIBLE_RASTERS=256
COVERAGE=0.65
MIN_GRAPHIC=9
MAX_GRAPHIC=0.82

def bounds(rect):
    v=tuple(float(x) for x in rect)
    if len(v)!=4 or not all(math.isfinite(x) for x in v):
        raise UnsafeRasterGeometry("Unbounded image geometry")
    return v

def clipped(values,page_rect):
    p,q,r,s=bounds(page_rect);out=[]
    for rect in values:
        a,b,c,d=bounds(rect)
        a,b,c,d=max(a,p),max(b,q),min(c,r),min(d,s)
        if a<c and b<d:
            out.append((a,b,c,d))
            if len(out)>MAX_VISIBLE_RASTERS: raise UnsafeRasterGeometry("Too many visible raster placements")
    return out

def area(rect):
    a,b,c,d=bounds(rect)
    return max(0,c-a)*max(0,d-b)

def union_area(rects):
    """Exact sweep over axis-aligned rectangle bounds; overlapping pixels count once."""
    if len(rects)>MAX_VISIBLE_RASTERS: raise UnsafeRasterGeometry("Too many visible raster placements")
    xx=sorted({x for a,b,c,d in rects for x in [a,c]})
    total=0.
    for a,c in zip(xx,xx[1:]):
        runs=sorted((r[1],r[3]) for r in rects if r[0]<c and r[2]>a)
        if not runs:continue
        y,z=runs[0]; covered=0.
        for top,bottom in runs[1:]:
            if top>z:covered+=z-y;y,z=top,bottom
            else:z=max(z,bottom)
        total+=(c-a)*(covered+z-y)
    return total

def near_full(rects,page_rect):
    return bool(rects) and union_area(rects)>=area(page_rect)*COVERAGE

def intersects(a,b):
    return max(a[0],b[0])<min(a[2],b[2]) and max(a[1],b[1])<min(a[3],b[3])

def assert_groups_retain_raster(visible,groups,page_rect):
    """Fail if real graphics grouping is about to drop a group touching source raster."""
    if not visible:return
    top=area(page_rect)*MAX_GRAPHIC
    for rect in groups:
        q=bounds(rect)
        size=area(q)
        if not MIN_GRAPHIC<=size<top and any(intersects(q,v) for v in visible):
            raise UnsafeRasterGeometry("Merged graphics group would lose source raster")
