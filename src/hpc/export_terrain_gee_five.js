// Paste into https://code.earthengine.google.com/ and click Run.
// Run each of the five export tasks in the Tasks panel, then download the
// resulting GeoTIFFs from the terrain_repair_gee folder in Google Drive.
// The transform matches the archived africa_slope_1km.tif exactly.

var crs = 'EPSG:4326';
var grid = [
  0.008983152841195214, 0, -180.0001388888889,
  0, -0.008983152841195214, 90.0038693784809
];

var dem = ee.Image('USGS/SRTMGL1_003').select('elevation');
var dem1km = dem.reproject({crs: crs, crsTransform: grid});
var slope1km = ee.Terrain.slope(dem1km);
var output = dem1km.toFloat().rename('elevation_m')
    .addBands(slope1km.toFloat().rename('slope_deg'))
    .unmask(-9999);

// Rectangles include a small margin around each country's GADM boundary.
// Final repair will use the country polygons and fill only missing pixels.
var areas = [
  {code: 'TZA', bbox: [29.20, -11.85, 40.55, -0.88]},
  {code: 'CIV', bbox: [-8.70, 4.26, -2.39, 10.84]},
  {code: 'COG', bbox: [11.10, -5.13, 18.75, 3.81]},
  {code: 'GMB', bbox: [-16.92, 12.96, -13.69, 13.93]},
  {code: 'SWZ', bbox: [30.69, -27.42, 32.24, -25.62]}
];

areas.forEach(function(area) {
  Export.image.toDrive({
    image: output,
    description: 'terrain_gee_' + area.code + '_1km',
    folder: 'terrain_repair_gee',
    fileNamePrefix: 'terrain_gee_' + area.code + '_1km',
    region: ee.Geometry.Rectangle(area.bbox, crs, false),
    crs: crs,
    crsTransform: grid,
    maxPixels: 1e8,
    fileFormat: 'GeoTIFF',
    formatOptions: {noData: -9999}
  });
});
