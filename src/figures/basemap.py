"""Render a geographic basemap with the same bounds as the road overlays."""

from pathlib import Path

from recalc.paths import configured_path, require_path


def render_background(output, width, height, extent):
    import geopandas as gpd
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    source = require_path(configured_path("AFRICA_BASEMAP_FILE", "<BASEMAP_FILE>"))
    countries = gpd.read_file(source).to_crs("EPSG:4326")
    fig = plt.figure(figsize=(width / 100, height / 100), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1])
    countries.plot(ax=ax, facecolor="#eeeeee", edgecolor="#999999", linewidth=0.35)
    xmin, ymin, xmax, ymax = extent
    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)
    ax.set_aspect("auto")
    ax.set_axis_off()
    output = require_path(Path(output))
    require_path(output.parent).mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=100, facecolor="white", pad_inches=0)
    plt.close(fig)
