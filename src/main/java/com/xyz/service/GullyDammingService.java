package com.xyz.service;

import org.geotools.data.shapefile.ShapefileDataStore;
import org.geotools.data.simple.SimpleFeatureCollection;
import org.geotools.data.simple.SimpleFeatureSource;
import org.geotools.data.store.ReprojectingFeatureCollection;
import org.geotools.feature.DefaultFeatureCollection;
import org.geotools.feature.simple.SimpleFeatureBuilder;
import org.geotools.feature.simple.SimpleFeatureTypeBuilder;
import org.geotools.geojson.feature.FeatureJSON;
import org.geotools.referencing.CRS;
import org.locationtech.jts.geom.Geometry;
import org.opengis.feature.simple.SimpleFeature;
import org.opengis.feature.simple.SimpleFeatureType;
import org.opengis.referencing.crs.CoordinateReferenceSystem;
import org.springframework.stereotype.Service;
import org.springframework.web.multipart.MultipartFile;

import java.io.File;
import java.io.StringWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardCopyOption;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;
import java.util.stream.Collectors;
import java.util.stream.Stream;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

@Service
public class GullyDammingService {

    private static final String[] REQUIRED_FIELDS = {
            "Qm", "Bm", "Qb", "Bb", "theta_deg"
    };

    public Map<String, Object> run(MultipartFile[] files,
                                   double cfThreshold,
                                   double gammaB,
                                   double gammaM,
                                   Map<String, String> basinALevels,
                                   File projectRoot) throws Exception {
        if (files == null || files.length == 0) {
            throw new IllegalArgumentException("没有上传文件");
        }
        if (!Double.isFinite(cfThreshold)) {
            throw new IllegalArgumentException("CF阈值无效");
        }
        if (!(gammaB > 0) || !(gammaM > 0)) {
            throw new IllegalArgumentException("密度参数必须大于0");
        }

        String jobId = "gully_dam_" + LocalDateTime.now().format(DateTimeFormatter.ofPattern("yyyyMMdd_HHmmss_SSS"))
                + "_" + UUID.randomUUID().toString().substring(0, 8);
        Path jobDir = new File(projectRoot, "data/gully_damming_jobs").toPath().resolve(jobId);
        Files.createDirectories(jobDir);
        saveUploads(files, jobDir);

        Path shpPath;
        try (Stream<Path> walk = Files.walk(jobDir)) {
            shpPath = walk.filter(path -> Files.isRegularFile(path)
                            && path.getFileName().toString().toLowerCase(Locale.ROOT).endsWith(".shp"))
                    .findFirst().orElseThrow(() -> new IllegalArgumentException("未找到 .shp 文件"));
        }
        String stem = shpPath.getFileName().toString().replaceFirst("(?i)\\.shp$", "");
        Path dbfPath = shpPath.getParent().resolve(stem + ".dbf");
        if (!Files.isRegularFile(dbfPath)) {
            throw new IllegalArgumentException("缺少同名 .dbf 属性表，无法读取 Qm/Bm/Qb/Bb/theta_deg 等计算字段");
        }

        ShapefileDataStore store = new ShapefileDataStore(shpPath.toUri().toURL());
        store.setCharset(StandardCharsets.UTF_8);
        try {
            SimpleFeatureSource featureSource = store.getFeatureSource();
            SimpleFeatureType sourceType = featureSource.getSchema();
            validateRequiredFields(sourceType);

            CoordinateReferenceSystem sourceCRS = sourceType.getCoordinateReferenceSystem();
            if (sourceCRS == null) {
                sourceCRS = CRS.decode("EPSG:4326", true);
            }
            CoordinateReferenceSystem targetCRS = CRS.decode("EPSG:4326", true);
            SimpleFeatureCollection sourceCollection = featureSource.getFeatures();
            if (!CRS.equalsIgnoreMetadata(sourceCRS, targetCRS)) {
                sourceCollection = new ReprojectingFeatureCollection(sourceCollection, targetCRS);
            }

            SimpleFeatureTypeBuilder typeBuilder = new SimpleFeatureTypeBuilder();
            typeBuilder.setName("gully_damming_result");
            typeBuilder.setCRS(targetCRS);
            typeBuilder.add("geometry", Geometry.class);
            typeBuilder.setDefaultGeometry("geometry");
            typeBuilder.add("haz_label", String.class);
            typeBuilder.add("cf_stat", String.class);
            typeBuilder.add("cf_threshold", Double.class);
            typeBuilder.add("sample_id", String.class);
            typeBuilder.add("basin_code", String.class);
            typeBuilder.add("v4_id", String.class);
            typeBuilder.add("gully_name", String.class);
            typeBuilder.add("receiver", String.class);
            typeBuilder.add("Qm", Double.class);
            typeBuilder.add("Bm", Double.class);
            typeBuilder.add("Qb", Double.class);
            typeBuilder.add("Bb", Double.class);
            typeBuilder.add("theta_deg", Double.class);
            typeBuilder.add("FR", Double.class);
            typeBuilder.add("CF", Double.class);
            typeBuilder.add("K_ratio", Double.class);
            typeBuilder.add("is_dam", String.class);
            typeBuilder.add("a_lvl", String.class);
            typeBuilder.add("b_lvl", String.class);
            SimpleFeatureType resultType = typeBuilder.buildFeatureType();
            SimpleFeatureBuilder resultBuilder = new SimpleFeatureBuilder(resultType);
            DefaultFeatureCollection resultCollection = new DefaultFeatureCollection();
            SimpleFeatureCollector collector = new SimpleFeatureCollector(resultBuilder, resultCollection);

            Map<String, Object> levels = new LinkedHashMap<>();
            levels.put("I", 0);
            levels.put("II", 0);
            levels.put("III", 0);
            levels.put("IV", 0);
            levels.put("NA", 0);

            int total = 0;
            int computed = 0;
            int excluded = 0;
            int dam = 0;
            try (var features = sourceCollection.features()) {
                while (features.hasNext()) {
                    SimpleFeature feature = features.next();
                    total++;
                    Geometry geometry = (Geometry) feature.getDefaultGeometry();
                    Map<String, Object> calculation = calculate(feature, cfThreshold, gammaB, gammaM, basinALevels);
                    boolean ok = Boolean.TRUE.equals(calculation.get("computed"));
                    String hazLabel = String.valueOf(calculation.get("hazLabel"));
                    String cfStat = String.valueOf(calculation.get("cfStat"));
                    if (ok) {
                        computed++;
                        if (Boolean.TRUE.equals(calculation.get("dam"))) dam++;
                    } else {
                        excluded++;
                    }
                    String levelKey = String.valueOf(calculation.get("hazKey"));
                    levels.put(levelKey, ((Number) levels.getOrDefault(levelKey, 0)).intValue() + 1);
                    collector.add(
                            geometry, hazLabel, cfStat, cfThreshold,
                            text(feature, "sample_id", "sampleId"),
                            text(feature, "basin_code", "basinCode"),
                            text(feature, "v4_id", "v4Id"),
                            text(feature, "dis_name", "name"),
                            text(feature, "receiver", "main_river"),
                            number(feature, "Qm", "qm"),
                            number(feature, "Bm", "bm"),
                            number(feature, "Qb", "qb"),
                            number(feature, "Bb", "bb"),
                            number(feature, "theta_deg", "theta", "th"),
                            number(calculation, "FR"),
                            number(calculation, "CF"),
                            number(calculation, "K_ratio"),
                            text(calculation, "is_dam"),
                            text(calculation, "aLevel"),
                            text(calculation, "bLevel"));
                }
            }

            StringWriter writer = new StringWriter();
            new FeatureJSON().writeFeatureCollection(resultCollection, writer);
            String geojson = writer.toString();
            Path resultFile = jobDir.resolve("result.geojson");
            Files.writeString(resultFile, geojson, StandardCharsets.UTF_8);

            Map<String, Object> summary = new LinkedHashMap<>();
            summary.put("jobId", jobId);
            summary.put("total", total);
            summary.put("computed", computed);
            summary.put("excluded", excluded);
            summary.put("dam", dam);
            summary.put("threshold", cfThreshold);
            summary.put("levels", levels);
            summary.put("resultFile", resultFile.toString());

            Map<String, Object> response = new LinkedHashMap<>();
            response.put("status", "ok");
            response.put("geojson", geojson);
            response.put("summary", summary);
            return response;
        } finally {
            store.dispose();
        }
    }

    private void saveUploads(MultipartFile[] files, Path jobDir) throws Exception {
        for (MultipartFile file : files) {
            if (file == null || file.isEmpty()) continue;
            String original = file.getOriginalFilename() == null ? "upload.bin" : file.getOriginalFilename();
            String safeName = Paths.get(original).getFileName().toString();
            Path target = jobDir.resolve(safeName).normalize();
            if (!target.startsWith(jobDir)) {
                throw new IllegalArgumentException("非法文件名：" + original);
            }
            Files.copy(file.getInputStream(), target, StandardCopyOption.REPLACE_EXISTING);
            if (safeName.toLowerCase(Locale.ROOT).endsWith(".zip")) {
                Path zipDir = jobDir.resolve(safeName + "_unzipped");
                Files.createDirectories(zipDir);
                unzip(target, zipDir);
            }
        }
    }

    private void unzip(Path zipFile, Path targetDir) throws Exception {
        try (ZipInputStream zis = new ZipInputStream(Files.newInputStream(zipFile))) {
            ZipEntry entry;
            while ((entry = zis.getNextEntry()) != null) {
                if (entry.isDirectory()) continue;
                Path target = targetDir.resolve(entry.getName()).normalize();
                if (!target.startsWith(targetDir)) {
                    throw new IllegalArgumentException("ZIP 中存在非法路径：" + entry.getName());
                }
                Files.createDirectories(target.getParent());
                Files.copy(zis, target, StandardCopyOption.REPLACE_EXISTING);
            }
        }
    }

    private void validateRequiredFields(SimpleFeatureType type) {
        List<String> missing = new ArrayList<>();
        for (String field : REQUIRED_FIELDS) {
            boolean found = type.getAttributeDescriptors().stream()
                    .anyMatch(descriptor -> descriptor.getLocalName().equalsIgnoreCase(field));
            if (!found) missing.add(field);
        }
        if (!missing.isEmpty()) {
            throw new IllegalArgumentException("SHP 属性字段不完整，缺少 " + String.join("、", missing)
                    + "。请确认同时上传 .dbf");
        }
    }

    private Map<String, Object> calculate(SimpleFeature feature,
                                          double cfThreshold,
                                          double defaultGammaB,
                                          double defaultGammaM,
                                          Map<String, String> basinALevels) {
        Map<String, Object> result = new LinkedHashMap<>();
        Double qm = number(feature, "Qm", "主河流量Qm_m3s", "qm");
        Double bm = number(feature, "Bm", "主河宽度Bm_m", "bm");
        Double qb = number(feature, "Qb", "泥石流流量Qb_m3s", "qb");
        Double bb = number(feature, "Bb", "泥石流沟宽Bb_m", "bb");
        Double theta = number(feature, "theta_deg", "入汇角theta_度", "theta", "th");
        Double gammaB = number(feature, "gamma_b", "泥石流密度gamma_b_gcm3", "gb");
        Double gammaM = number(feature, "gamma_m", "主河水密度gamma_m_gcm3", "gm");
        if (gammaB == null || !(gammaB > 0)) gammaB = defaultGammaB;
        if (gammaM == null || !(gammaM > 0)) gammaM = defaultGammaM;

        boolean valid = qm != null && qm > 0 && bm != null && bm > 0
                && qb != null && qb > 0 && bb != null && bb > 0
                && theta != null && Double.isFinite(theta);
        if (!valid) {
            result.put("computed", false);
            result.put("hazKey", "NA");
            result.put("hazLabel", "未参与计算");
            String reason = text(feature, "excl_rsn");
            result.put("cfStat", reason.isBlank() ? "参数不完整（存在非正或缺失值）" : reason);
            return result;
        }

        double qmUnit = qm / bm;
        double qbUnit = qb / bb;
        double fr = qmUnit / qbUnit;
        double angleTerm = -0.883 * Math.pow(1 - Math.cos(theta * Math.PI / 180.0), 2);
        double densityTerm = -2.587 * (gammaB / gammaM);
        double cf = Math.log(fr) + angleTerm + densityTerm;
        boolean dam = cf < cfThreshold;
        String bLevel = bLevel(cf, cfThreshold);
        String aLevel = aLevel(feature, basinALevels);
        String hazKey = hazard(bLevel, aLevel);
        String hazLabel = switch (hazKey) {
            case "I" -> "Ⅰ级 高";
            case "II" -> "Ⅱ级 较高";
            case "III" -> "Ⅲ级 中";
            default -> "Ⅳ级 低";
        };
        result.put("computed", true);
        result.put("dam", dam);
        result.put("hazKey", hazKey);
        result.put("hazLabel", hazLabel);
        result.put("cfStat", dam ? "可能堵江" : "未达堵江阈值");
        result.put("aLevel", aLevel);
        result.put("bLevel", bLevel);
        result.put("FR", fr);
        result.put("CF", cf);
        result.put("K_ratio", Math.exp(cfThreshold - cf));
        result.put("is_dam", dam ? "是" : "否");
        return result;
    }

    private Double number(Map<String, Object> values, String key) {
        Object value = values == null ? null : values.get(key);
        if (value instanceof Number number) return number.doubleValue();
        try {
            double parsed = Double.parseDouble(String.valueOf(value));
            return Double.isFinite(parsed) ? parsed : null;
        } catch (Exception ignored) {
            return null;
        }
    }

    private String text(Map<String, Object> values, String key) {
        Object value = values == null ? null : values.get(key);
        return value == null ? "" : String.valueOf(value);
    }

    private String aLevel(SimpleFeature feature, Map<String, String> basinALevels) {
        String parentCode = text(feature, "v4_id", "v4Id", "parent_code", "basin_code", "basinCode");
        String dynamicLevel = basinALevelForCode(basinALevels, parentCode);
        if (dynamicLevel != null && !dynamicLevel.isBlank()) return normalizeALevel(dynamicLevel);
        String level = text(feature, "grade_A", "准则层A级_发生条件");
        if (!level.isBlank()) return normalizeALevel(level);
        String source = text(feature, "src_level");
        if ("极高".equals(source)) return "A1";
        if ("高".equals(source)) return "A2";
        return "A3";
    }

    private String basinALevelForCode(Map<String, String> basinALevels, String basinCode) {
        if (basinALevels == null || basinALevels.isEmpty() || basinCode == null || basinCode.isBlank()) return "";
        String direct = basinALevels.get(basinCode);
        if (direct != null && !direct.isBlank()) return direct;
        String canonical = canonicalBasinCode(basinCode);
        for (Map.Entry<String, String> entry : basinALevels.entrySet()) {
            if (canonical.equals(canonicalBasinCode(entry.getKey()))) return entry.getValue();
        }
        return "";
    }

    private String canonicalBasinCode(String value) {
        String raw = String.valueOf(value == null ? "" : value).trim();
        Matcher matcher = Pattern.compile("\\d+").matcher(raw);
        String last = "";
        while (matcher.find()) last = matcher.group();
        if (!last.isEmpty()) return String.valueOf(Long.parseLong(last));
        return raw.toUpperCase(Locale.ROOT);
    }

    private String normalizeALevel(String value) {
        String level = String.valueOf(value == null ? "" : value).trim().toUpperCase(Locale.ROOT);
        if ("A1*".equals(level) || "A0".equals(level)) return "A1";
        if ("A1".equals(level) || "A2".equals(level) || "A3".equals(level)) return level;
        if ("极高".equals(level)) return "A1";
        if ("高".equals(level)) return "A2";
        return "A3";
    }

    private String bLevel(double cf, double threshold) {
        double b1 = round4(threshold + threshold * 0.10);
        double b2 = round4(threshold + threshold * 0.05);
        double b4 = round4(threshold - threshold * 0.10);
        if (cf < b1) return "B1";
        if (cf < b2) return "B2";
        if (cf < threshold) return "B3";
        if (cf < b4) return "B4";
        return "B5";
    }

    private String hazard(String b, String a) {
        String key = "A3".equals(a) ? "A3" : ("A2".equals(a) ? "A2" : "A1");
        return switch (b) {
            case "B1" -> "A1".equals(key) || "A2".equals(key) ? "I" : "II";
            case "B2" -> "A1".equals(key) ? "I" : "II";
            case "B3" -> "II";
            case "B4" -> "A3".equals(key) ? "IV" : "III";
            default -> "IV";
        };
    }

    private double round4(double value) {
        return Math.round(value * 10000.0) / 10000.0;
    }

    private Double number(SimpleFeature feature, String... aliases) {
        for (String alias : aliases) {
            String field = fieldName(feature.getFeatureType(), alias);
            if (field == null) continue;
            Object value = feature.getAttribute(field);
            if (value == null) continue;
            try {
                double parsed = Double.parseDouble(String.valueOf(value).trim());
                if (Double.isFinite(parsed)) return parsed;
            } catch (Exception ignored) {
            }
        }
        return null;
    }

    private String text(SimpleFeature feature, String... aliases) {
        for (String alias : aliases) {
            String field = fieldName(feature.getFeatureType(), alias);
            if (field == null) continue;
            Object value = feature.getAttribute(field);
            if (value != null && !String.valueOf(value).trim().isEmpty()) {
                return String.valueOf(value).trim();
            }
        }
        return "";
    }

    private String fieldName(SimpleFeatureType type, String alias) {
        return type.getAttributeDescriptors().stream()
                .map(descriptor -> descriptor.getLocalName())
                .filter(name -> name.equalsIgnoreCase(alias))
                .findFirst().orElse(null);
    }

    private static final class SimpleFeatureCollector {
        private final SimpleFeatureBuilder builder;
        private final DefaultFeatureCollection collection;

        private SimpleFeatureCollector(SimpleFeatureBuilder builder, DefaultFeatureCollection collection) {
            this.builder = builder;
            this.collection = collection;
        }

        private void add(Geometry geometry, String hazLabel, String cfStat, double threshold,
                           String sampleId, String basinCode, String v4Id,
                           String gullyName, String receiver,
                           Double qm, Double bm, Double qb, Double bb, Double theta,
                           Double fr, Double cf, Double kRatio, String isDam, String aLevel, String bLevel) {
            builder.add(geometry);
            builder.add(hazLabel);
            builder.add(cfStat);
            builder.add(threshold);
            builder.add(sampleId);
            builder.add(basinCode);
            builder.add(v4Id);
            builder.add(gullyName);
            builder.add(receiver);
            builder.add(qm);
            builder.add(bm);
            builder.add(qb);
            builder.add(bb);
            builder.add(theta);
            builder.add(fr);
            builder.add(cf);
            builder.add(kRatio);
            builder.add(isDam);
            builder.add(aLevel);
            builder.add(bLevel);
            collection.add(builder.buildFeature(null));
        }
    }
}
