"""Draws the flat Kilopo icon (vector, any size). Needs: pip install cairocffi. Run: python make_logo.py"""
import math

import cairocffi as cairo
BG=(0x0B,0x0B,0x0C); SLATE=(0x3A,0x3B,0x44); GRAY=(0x8C,0x8A,0x82); CREAM=(0xED,0xEA,0xE3)
def c(rgb): return tuple(v/255 for v in rgb)
def rr(ctx,x,y,w,h,r):
    ctx.new_sub_path(); ctx.arc(x+w-r,y+r,r,-math.pi/2,0); ctx.arc(x+w-r,y+h-r,r,0,math.pi/2)
    ctx.arc(x+r,y+h-r,r,math.pi/2,math.pi); ctx.arc(x+r,y+r,r,math.pi,1.5*math.pi); ctx.close_path()
def poly_round(ctx, pts, r):
    # polygon with rounded corners
    n=len(pts)
    def lerp(a,b,t): return (a[0]+(b[0]-a[0])*t, a[1]+(b[1]-a[1])*t)
    def dist(a,b): return math.hypot(b[0]-a[0],b[1]-a[1])
    ctx.new_path()
    for i in range(n):
        p0,p1,p2=pts[i-1],pts[i],pts[(i+1)%n]
        a=lerp(p1,p0,min(.5,r/dist(p0,p1))); b=lerp(p1,p2,min(.5,r/dist(p1,p2)))
        if i==0: ctx.move_to(*a)
        else: ctx.line_to(*a)
        ctx.curve_to(*p1,*p1,*b)
    ctx.close_path()
def icon(S, tile=True, path=None):
    surf=cairo.ImageSurface(cairo.FORMAT_ARGB32,S,S); ctx=cairo.Context(surf); k=S/512
    ctx.scale(k,k)
    if tile:
        rr(ctx,0,0,512,512,112); ctx.set_source_rgb(*c(BG)); ctx.fill()
    ctx.save(); ctx.translate(256,256); ctx.scale(1.07,1.07); ctx.translate(-256,-251)
    # speed stripes: stacked pills, back ones darker (like the stacked cards)
    H=40
    stripes=[(150,150,148,GRAY),(196,104,178,SLATE),(246,86,196,SLATE),(296,124,166,GRAY)]
    for y,x,w,col in stripes:
        rr(ctx,x,y,w,H,H/2); ctx.set_source_rgb(*c(col)); ctx.fill()
    # K: lower leg (warm gray) under the upper arm (cream), like the cards' overlap
    poly_round(ctx,[(262,262),(318,214),(420,334),(420,352),(360,352)],14); ctx.set_source_rgb(*c(GRAY)); ctx.fill()
    poly_round(ctx, [(258, 248), (366, 150), (426, 150), (426, 166), (282, 300), (258, 300)], 16)
    ctx.set_source_rgb(*c(CREAM)); ctx.fill()
    ctx.restore()
    if path: surf.write_to_png(path)
    return surf
if __name__ == "__main__":
    icon(512, path="kilopo-icon.png")
