// Live CPU/GPU parity for raw GGML Q1_0/Q2_0 MoE, at Inkling dimensions.
const std = @import("std");
const gpu = @import("gpu.zig");
const kernels = @import("kernels_inkling2.zig");
const os = @import("os.zig");

fn value(raw: []const u8, index: usize, comptime bits: u32) f32 {
    const block_elems = if (bits == 1) 128 else 64;
    const block = raw[(index / block_elems) * 18 ..][0..18];
    const d: f32 = @floatCast(@as(f16, @bitCast(std.mem.readInt(u16, block[0..2], .little))));
    const within = index % block_elems;
    const q = (block[2 + within / (8 / bits)] >> @as(u3, @intCast((within % (8 / bits)) * bits))) & ((1 << bits) - 1);
    const signed: i32 = if (bits == 1) 2 * @as(i32, q) - 1 else @as(i32, q) - 1;
    return d * @as(f32, @floatFromInt(signed));
}

fn fixture(a: std.mem.Allocator, elements: usize, comptime bits: u32) ![]u8 {
    const raw = try a.alloc(u8, elements / (if (bits == 1) @as(usize, 128) else 64) * 18);
    for (0..raw.len / 18) |b| {
        const scale: f16 = @floatCast(@as(f32, @floatFromInt(@as(i32, @intCast(b % 17)) - 8)) / 128.0);
        std.mem.writeInt(u16, raw[b * 18 ..][0..2], @bitCast(scale), .little);
        for (0..16) |j| raw[b * 18 + 2 + j] = @truncate((b * 97 + j * 53 + (b >> 3)) ^ (j * 19));
    }
    return raw;
}

fn situ(g: f64, u: f64) f64 {
    return 4 * std.math.tanh(g / 4) / (1 + @exp(-g)) * 25 * std.math.tanh(u / 25);
}

pub fn run(a: std.mem.Allocator, ctx: *gpu.Context) !bool {
    var ok = true;
    inline for (.{ 1, 2 }) |bits| {
        if (!try check(a, ctx, bits)) ok = false;
    }
    return ok;
}

fn check(a: std.mem.Allocator, ctx: *gpu.Context, comptime bits: u32) !bool {
    const h = 2304;
    const i = 1152;
    const rows = 2;
    const topk = 8;
    const experts = 9;
    const gu = try fixture(a, experts * 2 * i * h, bits);
    defer a.free(gu);
    const dn = try fixture(a, experts * h * i, bits);
    defer a.free(dn);
    const x = try a.alloc(f32, rows * h);
    defer a.free(x);
    for (x, 0..) |*v, j| v.* = @as(f32, @floatFromInt(@as(i32, @intCast(j * 31 % 127)) - 63)) / 512;
    var ids: [rows * topk]u32 = undefined;
    var rw: [rows * topk]f32 = undefined;
    for (&ids, &rw, 0..) |*id, *weight, j| {
        id.* = @intCast((j * 5 + 8) % experts);
        weight.* = @as(f32, @floatFromInt(j % 7 + 1)) / 32;
    }
    const expected = try a.alloc(f64, rows * topk * i);
    defer a.free(expected);
    for (0..rows * topk) |s| {
        for (0..i) |r| {
            var g: f64 = 0;
            var u: f64 = 0;
            const base = (@as(usize, ids[s]) * 2 * i + r) * h;
            for (0..h) |k| {
                const xv: f64 = x[s / topk * h + k];
                g += @as(f64, value(gu, base + k, bits)) * xv;
                u += @as(f64, value(gu, base + i * h + k, bits)) * xv;
            }
            expected[s * i + r] = situ(g, u);
        }
    }
    const xb = try ctx.allocDeviceBuffer(x.len * 4);
    defer ctx.freeBuffer(xb);
    const gb = try ctx.allocDeviceBuffer(gu.len);
    defer ctx.freeBuffer(gb);
    const db = try ctx.allocDeviceBuffer(dn.len);
    defer ctx.freeBuffer(db);
    const ib = try ctx.allocDeviceBuffer(@sizeOf(@TypeOf(ids)));
    defer ctx.freeBuffer(ib);
    const rb = try ctx.allocDeviceBuffer(@sizeOf(@TypeOf(rw)));
    defer ctx.freeBuffer(rb);
    const ab = try ctx.allocDeviceBuffer(expected.len * 4);
    defer ctx.freeBuffer(ab);
    const yb = try ctx.allocDeviceBuffer(rows * h * 4);
    defer ctx.freeBuffer(yb);
    try ctx.upload(xb, 0, std.mem.sliceAsBytes(x));
    try ctx.upload(gb, 0, gu);
    try ctx.upload(db, 0, dn);
    try ctx.upload(ib, 0, std.mem.asBytes(&ids));
    try ctx.upload(rb, 0, std.mem.asBytes(&rw));
    const gs = try kernels.buildInk2MoeGuSituLowbit(a, bits);
    defer a.free(gs);
    const ds = try kernels.buildInk2MoeDownCombineLowbit(a, bits);
    defer a.free(ds);
    const gp = try ctx.createPipeline(gs, "ink2_lowbit_gu_test", true);
    defer ctx.destroyPipeline(gp);
    const dp = try ctx.createPipeline(ds, "ink2_lowbit_down_test", true);
    defer ctx.destroyPipeline(dp);
    const cb = ctx.beginCommandBuffer();
    var enc = cb.beginCompute();
    enc.setPipeline(gp);
    enc.setBuffer(xb, 0, 0);
    enc.setBuffer(gb, 0, 1);
    enc.setBuffer(ib, 0, 2);
    enc.setBuffer(ab, 0, 3);
    enc.setU32Pair(rows, h, 4);
    enc.setU32Pair(i, topk, 5);
    enc.dispatchGroups(i / 4, topk, rows);
    enc.barrier();
    enc.setPipeline(dp);
    enc.setBuffer(ab, 0, 0);
    enc.setBuffer(db, 0, 1);
    enc.setBuffer(ib, 0, 2);
    enc.setBuffer(rb, 0, 3);
    enc.setBuffer(yb, 0, 4);
    enc.setU32Pair(rows, h, 5);
    enc.setU32Pair(i, topk, 6);
    enc.dispatchGroups(h / 4, rows, 1);
    enc.end();
    try cb.commit();
    try ctx.waitIdle();
    const actual = try a.alloc(f32, expected.len);
    defer a.free(actual);
    var y: [rows * h]f32 = undefined;
    try ctx.download(ab, 0, std.mem.sliceAsBytes(actual));
    try ctx.download(yb, 0, std.mem.asBytes(&y));
    var max_gu: f64 = 0;
    var max_dn: f64 = 0;
    var ok = true;
    for (actual, expected) |got, want| {
        const err = @abs(got - want);
        max_gu = @max(max_gu, err);
        if (!std.math.isFinite(got) or err > 2e-4 + 2e-4 * @abs(want)) ok = false;
    }
    for (y, 0..) |got, j| {
        const row = j / h;
        const r = j % h;
        var want: f64 = 0;
        for (0..topk) |s| {
            const slot = row * topk + s;
            var dot: f64 = 0;
            for (0..i) |k| dot += @as(f64, value(dn, (@as(usize, ids[slot]) * h + r) * i + k, bits)) * expected[slot * i + k];
            want += dot * rw[slot];
        }
        const err = @abs(got - want);
        max_dn = @max(max_dn, err);
        if (!std.math.isFinite(got) or err > 5e-4 + 5e-4 * @abs(want)) ok = false;
    }
    var buf: [256]u8 = undefined;
    os.writeStdout(try std.fmt.bufPrint(&buf, "Inkling raw Q{d}_0 GPU parity: {s}, GU max_abs={e}, down max_abs={e} (H=2304 I=1152 rows=2 topk=8)\n", .{ bits, if (ok) "PASS" else "FAIL", max_gu, max_dn }));
    return ok;
}
