from pathlib import Path
import ctypes, subprocess
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra


def test_weighted_tree_flow_matches_explicit_paths_with_zero_synthetic_edge(tmp_path):
    source = Path(__file__).parents[1] / "src/hpc/weighted_tree_ni.cpp"
    lib = tmp_path / "tree.so"
    subprocess.run(
        ["g++", "-O2", "-std=c++11", "-shared", "-fPIC", str(source), "-o", str(lib)],
        check=True,
    )
    a = np.array([0, 1, 0, 2], dtype=np.int32)
    b = np.array([1, 2, 2, 3], dtype=np.int32)
    w = np.array([1.0, 1.0, 5.0, 0.0])
    ids = np.arange(4, dtype=np.int32)
    g = coo_matrix((np.r_[w, w], (np.r_[a, b], np.r_[b, a])), shape=(4, 4)).tocsr()
    eid = (
        coo_matrix((np.r_[ids, ids], (np.r_[a, b], np.r_[b, a])), shape=g.shape)
        .tocsr()
        .data.astype(np.int32)
    )
    dist, pred = dijkstra(g, directed=False, indices=0, return_predecessors=True)
    targets = np.array([2, 3], dtype=np.int32)
    weights = np.array([1.5, 2.5])
    scores = np.zeros(4)
    f = ctypes.CDLL(str(lib)).accumulate_tree
    i = ctypes.POINTER(ctypes.c_int32)
    d = ctypes.POINTER(ctypes.c_double)
    f.argtypes = [ctypes.c_int, i, i, i, i, i, d, ctypes.c_int, d]
    f.restype = ctypes.c_int
    ptr = lambda x, t: x.ctypes.data_as(ctypes.POINTER(t))
    assert (
        f(
            4,
            ptr(pred, ctypes.c_int32),
            ptr(g.indptr, ctypes.c_int32),
            ptr(g.indices, ctypes.c_int32),
            ptr(eid, ctypes.c_int32),
            ptr(targets, ctypes.c_int32),
            ptr(weights, ctypes.c_double),
            2,
            ptr(scores, ctypes.c_double),
        )
        == 0
    )
    np.testing.assert_allclose(scores, [4.0, 4.0, 0.0, 2.5])


def test_streamed_population_aggregation_reproduces_original_float32_blocks(tmp_path):
    import rasterio
    from rasterio.transform import from_origin
    from hpc.worldpop_study49 import aggregate_legacy_grid

    raw = np.arange(48, dtype=np.float32).reshape(6, 8)
    raw[1, 2] = -9999
    p = tmp_path / "p.tif"
    with rasterio.open(
        p,
        "w",
        driver="GTiff",
        height=6,
        width=8,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=from_origin(0, 3, 0.25, 0.25),
        nodata=-9999,
    ) as dst:
        dst.write(raw, 1)
    with rasterio.open(p) as src:
        got, scale, _ = aggregate_legacy_grid(src)
    assert scale == 2
    clean = np.where(raw == -9999, 0, raw)
    expected = clean.reshape(3, 2, 4, 2).sum(axis=(1, 3))
    np.testing.assert_array_equal(got, expected)
