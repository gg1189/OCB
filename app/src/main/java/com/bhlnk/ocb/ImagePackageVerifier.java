package com.bhlnk.ocb;

import android.content.ContentResolver;
import android.database.Cursor;
import android.net.Uri;
import android.provider.DocumentsContract;
import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/** Read-only integrity checking for schema-v2 image packages. No partition I/O. */
final class ImagePackageVerifier {
    private static final int MAX_MANIFEST = 1024 * 1024;
    private static final int MAX_IMAGES = 256;
    private static final long MAX_IMAGE = 32L << 30;
    private static final long MAX_TOTAL = 64L << 30;
    private static final String MANIFEST = "manifest.json";
    private static final String IMG = "images/";

    interface Progress { void update(String name, long bytes); }

    static final class Result {
        final String device, version, region;
        final int logical, physical;
        final long bytes;
        Result(String device, String version, String region, int logical, int physical, long bytes) {
            this.device = device; this.version = version; this.region = region;
            this.logical = logical; this.physical = physical; this.bytes = bytes;
        }
        String summary() {
            return device + "\n" + version + " (" + region + ")\n\n"
                    + (logical + physical) + " images verified\n"
                    + logical + " logical / " + physical + " physical\n"
                    + String.format(Locale.ROOT, "%.2f GB", bytes / 1e9)
                    + "\n\nHashes match the supplied manifest. This does not authenticate the package "
                    + "or establish device compatibility. Image installation is not enabled.";
        }
    }
    private static final class Digest {
        final long bytes;
        final String sha;
        Digest(long bytes, String sha) { this.bytes = bytes; this.sha = sha; }
    }
    private static final class Image {
        final String name, entry, sha, kind;
        final long bytes, capacity;
        Image(JSONObject item) throws Exception {
            name = item.getString("name");
            entry = item.getString("entry");
            sha = item.getString("sha256").toLowerCase(Locale.ROOT);
            kind = item.getString("kind");
            bytes = number(item, "bytes");
            capacity = number(item, "capacity");
            if (!name.matches("[A-Za-z0-9_]{1,80}") || !entry.equals(IMG + name + ".img")
                    || !sha.matches("[0-9a-f]{64}") || bytes <= 0 || bytes > MAX_IMAGE
                    || capacity < bytes || (!kind.equals("logical") && !kind.equals("physical"))) {
                throw new IOException("Invalid image declaration: " + name);
            }
        }
    }
    private static final class Manifest {
        final JSONObject json;
        final Map<String, Image> images = new LinkedHashMap<>();
        final long bytes;
        final int logical, physical;
        Manifest(String text) throws Exception {
            json = new JSONObject(text);
            if (number(json, "schemaVersion") != 2) throw new IOException("Unsupported manifest schema");
            String device = json.getString("deviceId");
            String version = json.getString("targetVersion");
            String region = json.getString("targetRegion");
            if (device.trim().isEmpty() || version.trim().isEmpty() || region.trim().isEmpty())
                throw new IOException("Missing device or target metadata");
            long group = number(json, "groupBytes"), superBytes = number(json, "superBytes");
            if (group <= 0 || superBytes < group) throw new IOException("Invalid super/group capacity");
            JSONArray items = json.getJSONArray("images");
            if (items.length() == 0 || items.length() > MAX_IMAGES)
                throw new IOException("Invalid image count");
            Set<String> names = new LinkedHashSet<>();
            long total = 0, logicalCapacity = 0;
            int l = 0, p = 0;
            for (int i = 0; i < items.length(); i++) {
                Image image = new Image(items.getJSONObject(i));
                if (!names.add(image.name) || images.put(image.entry, image) != null)
                    throw new IOException("Duplicate image: " + image.name);
                total = Math.addExact(total, image.bytes);
                if (total > MAX_TOTAL) throw new IOException("Image package exceeds supported size");
                if (image.kind.equals("logical")) {
                    l++;
                    logicalCapacity = Math.addExact(logicalCapacity, image.capacity);
                } else p++;
            }
            if (logicalCapacity > group) throw new IOException("Logical images exceed declared group");
            Set<String> required = new LinkedHashSet<>();
            JSONArray entries = json.getJSONArray("requiredPartitions");
            for (int i = 0; i < entries.length(); i++) {
                if (!required.add(entries.getString(i))) throw new IOException("Duplicate required partition");
            }
            if (!required.equals(names)) throw new IOException("Required partition list does not match images");
            bytes = total; logical = l; physical = p;
        }
        Result verify(Map<String, Digest> actual) throws Exception {
            if (!actual.keySet().equals(images.keySet())) throw new IOException("Missing or unexpected image files");
            for (Image image : images.values()) {
                Digest d = actual.get(image.entry);
                if (d.bytes != image.bytes) throw new IOException("Size mismatch: " + image.name);
                if (!d.sha.equals(image.sha)) throw new IOException("SHA-256 mismatch: " + image.name);
            }
            return new Result(json.getString("deviceId"), json.getString("targetVersion"),
                    json.getString("targetRegion"), logical, physical, bytes);
        }
    }
    private static long number(JSONObject json, String key) throws Exception {
        Object value = json.get(key);
        if (!(value instanceof Integer) && !(value instanceof Long))
            throw new IOException("Expected integer: " + key);
        return ((Number) value).longValue();
    }
    private static void check(AtomicBoolean cancel) throws IOException {
        if (cancel.get() || Thread.currentThread().isInterrupted()) throw new IOException("Cancelled");
    }
    private static String readManifest(InputStream in, AtomicBoolean cancel) throws Exception {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buf = new byte[8192];
        int n;
        while ((n = in.read(buf)) != -1) {
            check(cancel);
            if (out.size() + n > MAX_MANIFEST) throw new IOException("Manifest too large");
            out.write(buf, 0, n);
        }
        return new String(out.toByteArray(), StandardCharsets.UTF_8);
    }
    private static Digest hash(InputStream in, String name, long limit,
                               AtomicBoolean cancel, Progress progress) throws Exception {
        MessageDigest md = MessageDigest.getInstance("SHA-256");
        byte[] buf = new byte[256 * 1024];
        long bytes = 0, last = 0;
        int n;
        progress.update(name, 0);
        while ((n = in.read(buf)) != -1) {
            check(cancel);
            bytes += n;
            if (bytes > limit) throw new IOException("Image exceeds expected size: " + name);
            md.update(buf, 0, n);
            if (bytes - last >= (16L << 20)) { progress.update(name, bytes); last = bytes; }
        }
        StringBuilder hex = new StringBuilder(64);
        for (byte b : md.digest()) {
            hex.append(Character.forDigit((b >>> 4) & 15, 16));
            hex.append(Character.forDigit(b & 15, 16));
        }
        return new Digest(bytes, hex.toString());
    }
    private static InputStream open(ContentResolver cr, Uri uri) throws IOException {
        InputStream in = cr.openInputStream(uri);
        if (in == null) throw new IOException("Unable to open selected file");
        return in;
    }

    static Result verifyZip(ContentResolver cr, Uri uri, AtomicBoolean cancel, Progress progress) throws Exception {
        Map<String, Digest> actual = new LinkedHashMap<>();
        Manifest manifest = null;
        long total = 0;
        try (InputStream raw = open(cr, uri); ZipInputStream zip = new ZipInputStream(raw)) {
            ZipEntry ze;
            while ((ze = zip.getNextEntry()) != null) {
                check(cancel);
                String path = ze.getName();
                if (ze.isDirectory() && path.equals(IMG)) {
                    if (zip.read() != -1) throw new IOException("Unexpected directory data");
                } else if (!ze.isDirectory() && path.equals(MANIFEST)) {
                    if (manifest != null) throw new IOException("Duplicate manifest");
                    manifest = new Manifest(readManifest(zip, cancel));
                } else if (!ze.isDirectory() && path.matches("images/[A-Za-z0-9_]{1,80}\\.img")) {
                    if (actual.containsKey(path) || actual.size() >= MAX_IMAGES)
                        throw new IOException("Duplicate or excessive image entries");
                    Image expected = manifest == null ? null : manifest.images.get(path);
                    if (manifest != null && expected == null) throw new IOException("Unexpected image: " + path);
                    long limit = Math.min(MAX_TOTAL - total, expected == null ? MAX_IMAGE : expected.bytes);
                    Digest d = hash(zip, path, limit, cancel, progress);
                    actual.put(path, d);
                    total = Math.addExact(total, d.bytes);
                } else throw new IOException("Unexpected package entry: " + path);
                zip.closeEntry();
            }
        }
        check(cancel);
        if (manifest == null) throw new IOException("Missing manifest.json");
        return manifest.verify(actual);
    }

    private static final class Document {
        final Uri uri;
        final boolean directory;
        Document(Uri uri, boolean directory) { this.uri = uri; this.directory = directory; }
    }
    private static Map<String, Document> children(ContentResolver cr, Uri tree, Uri dir) throws Exception {
        Map<String, Document> out = new LinkedHashMap<>();
        Uri list = DocumentsContract.buildChildDocumentsUriUsingTree(tree, DocumentsContract.getDocumentId(dir));
        String[] columns = {DocumentsContract.Document.COLUMN_DOCUMENT_ID,
                DocumentsContract.Document.COLUMN_DISPLAY_NAME, DocumentsContract.Document.COLUMN_MIME_TYPE};
        try (Cursor c = cr.query(list, columns, null, null, null)) {
            if (c == null) throw new IOException("Cannot read selected folder");
            while (c.moveToNext()) {
                String id = c.getString(0), name = c.getString(1), mime = c.getString(2);
                if (out.size() > MAX_IMAGES + 2) throw new IOException("Excessive folder entries");
                if (out.put(name, new Document(DocumentsContract.buildDocumentUriUsingTree(tree, id),
                        DocumentsContract.Document.MIME_TYPE_DIR.equals(mime))) != null)
                    throw new IOException("Duplicate document name: " + name);
            }
        }
        return out;
    }
    static Result verifyFolder(ContentResolver cr, Uri tree, AtomicBoolean cancel, Progress progress) throws Exception {
        Uri root = DocumentsContract.buildDocumentUriUsingTree(tree, DocumentsContract.getTreeDocumentId(tree));
        Map<String, Document> rootEntries = children(cr, tree, root);
        Document manifestFile = rootEntries.get(MANIFEST), imagesDir = rootEntries.get("images");
        if (manifestFile == null || manifestFile.directory || imagesDir == null || !imagesDir.directory)
            throw new IOException("Select the folder containing manifest.json and images/");
        Manifest manifest;
        try (InputStream in = open(cr, manifestFile.uri)) {
            manifest = new Manifest(readManifest(in, cancel));
        }
        Map<String, Document> entries = children(cr, tree, imagesDir.uri);
        if (entries.size() != manifest.images.size()) throw new IOException("Missing or unexpected image files");
        Map<String, Digest> actual = new LinkedHashMap<>();
        for (Image image : manifest.images.values()) {
            check(cancel);
            Document file = entries.get(image.name + ".img");
            if (file == null || file.directory) throw new IOException("Missing image: " + image.entry);
            try (InputStream in = open(cr, file.uri)) {
                actual.put(image.entry, hash(in, image.entry, image.bytes, cancel, progress));
            }
        }
        check(cancel);
        return manifest.verify(actual);
    }
}
