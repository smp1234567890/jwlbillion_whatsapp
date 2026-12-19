import React, { useState, useEffect, useMemo } from "react";
import axios from "axios";
import ExcelJS from "exceljs";
import {
  ShoppingBag,
  Search,
  ExternalLink,
  RefreshCw,
  Tag,
  Store,
  Layers,
  ArrowUpDown,
  Filter,
  CheckCircle2,
  XCircle,
  Copy,
  Check,
  Download,
  Table as TableIcon,
  Grid as GridIcon,
  FileSpreadsheet,
  FileText,
  Printer
} from "lucide-react";

// Known Jewelry materials and colors for smart fallback extraction
const KNOWN_MATERIALS = [
  "American Diamond",
  "Gold Plated",
  "Silver Plated",
  "Rose Gold",
  "Brass",
  "Copper",
  "Sterling Silver",
  "Alloy",
  "Diamond",
  "Cubic Zirconia",
  "Pearl",
  "Kundan",
  "Oxidised",
  "Stainless Steel",
  "Beads"
];

const KNOWN_COLORS = [
  "Rose Gold",
  "Gold",
  "Silver",
  "White",
  "Pink",
  "Green",
  "Blue",
  "Red",
  "Black",
  "Yellow",
  "Maroon",
  "Ruby",
  "Emerald",
  "Multi-color"
];

function extractProductAttributes(product) {
  const title = product.title || "";
  const rawHtml = product.body_html || "";
  const cleanDesc = rawHtml.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim();
  const fullText = `${title} ${cleanDesc}`;

  // Check product options or variants first
  let material = "";
  let colour = "";

  if (Array.isArray(product.options)) {
    const matOpt = product.options.find(
      (o) => o.name && /material|metal/i.test(o.name)
    );
    if (matOpt && matOpt.values?.length) {
      material = matOpt.values.join(", ");
    }
    const colOpt = product.options.find(
      (o) => o.name && /color|colour/i.test(o.name)
    );
    if (colOpt && colOpt.values?.length) {
      colour = colOpt.values.join(", ");
    }
  }

  // Regex fallback from title & description
  if (!material) {
    const matchedMat = [];
    KNOWN_MATERIALS.forEach((m) => {
      const reg = new RegExp(`\\b${m}\\b`, "i");
      if (reg.test(fullText)) {
        matchedMat.push(m);
      }
    });
    material = Array.from(new Set(matchedMat)).join(", ") || "Fashion Jewellery";
  }

  if (!colour) {
    const matchedCol = [];
    KNOWN_COLORS.forEach((c) => {
      const reg = new RegExp(`\\b${c}\\b`, "i");
      if (reg.test(fullText)) {
        matchedCol.push(c);
      }
    });
    colour = Array.from(new Set(matchedCol)).join(", ") || "Gold";
  }

  // SKU extraction: variant sku or fallback to product id
  const variants = product.variants || [];
  const variantSkus = variants.map((v) => v.sku).filter(Boolean);
  const sku = product.sku || variantSkus.join(", ") || (product.id ? String(product.id) : "-");

  // Packing Size / Quantity extraction
  let packingSize = "";

  // 1. Check options for Size or Pack
  if (Array.isArray(product.options)) {
    const sizeOpt = product.options.find(
      (o) => o.name && /size|pack|quantity|dimension|net qty/i.test(o.name)
    );
    if (sizeOpt && sizeOpt.values?.length) {
      const validVals = sizeOpt.values.filter((v) => v && v !== "Default Title");
      if (validVals.length) {
        packingSize = validVals.join(", ");
      }
    }
  }

  // 2. Check Package Includes / Contains / Pack Contains in description
  if (!packingSize) {
    const pkgMatch = cleanDesc.match(
      /(?:Package\s*Includes?|Package\s*Contains|Pack\s*Contains|Box\s*Contains|Items?\s*Included|Net\s*Quantity)\s*[:#-]?\s*([^🎁✨🔍\n•|]+)/i
    );
    if (pkgMatch && pkgMatch[1]) {
      let val = pkgMatch[1].trim();
      val = val.replace(/(?:Care Instructions|Jewellery Care|Product Details|Brand:|Style:).*$/i, "").trim();
      val = val.split(/[🎁✨🔍\n•|]/)[0].trim();
      if (val.length > 45) {
        val = val.slice(0, 45).trim();
      }
      if (val) {
        packingSize = val;
      }
    }
  }

  // 3. Check Pack of N or Set of N
  if (!packingSize) {
    const packMatch = fullText.match(
      /\b(pack\s*of\s*\d+|set\s*of\s*\d+|\d+\s*pcs?|\d+\s*pieces?|1\s*pair\s*\(\d+\s*earrings?\)|1\s*pair)\b/i
    );
    if (packMatch && packMatch[1]) {
      packingSize = packMatch[1].replace(/\b\w/g, (c) => c.toUpperCase());
    }
  }

  // 4. Fallback based on product category & title
  if (!packingSize) {
    const lowerTitle = title.toLowerCase();
    const lowerType = (product.product_type || "").toLowerCase();
    if (lowerType.includes("set") || lowerTitle.includes("necklace set")) {
      packingSize = "1 Set (1 Necklace + 1 Pair Earrings)";
    } else if (lowerType.includes("earring") || lowerTitle.includes("earring")) {
      packingSize = "1 Pair (2 Earrings)";
    } else if (lowerType.includes("bangle") || lowerTitle.includes("bangle") || lowerTitle.includes("kada")) {
      packingSize = "1 Piece / Bangle";
    } else if (lowerType.includes("watch") || lowerTitle.includes("watch")) {
      packingSize = "1 Piece (1 Watch)";
    } else if (lowerType.includes("ring") || lowerTitle.includes("ring")) {
      packingSize = "1 Piece (1 Ring)";
    } else if (lowerTitle.includes("mangalsutra")) {
      packingSize = "1 Piece (1 Mangalsutra)";
    } else {
      packingSize = "1 Piece";
    }
  }

  // Costing Amount & Listing Amount
  // In retail/e-commerce:
  // Listing Amount = Selling / Catalog Listing Price (first variant price)
  // Costing Amount = MRP / Compare at price or Purchase/Inventory cost
  const listingAmount = product.price ? parseFloat(product.price).toFixed(2) : "0.00";
  const costingAmount = product.compare_at_price
    ? parseFloat(product.compare_at_price).toFixed(2)
    : listingAmount;

  // Tags
  const tagsStr = Array.isArray(product.tags)
    ? product.tags.join(", ")
    : (product.tags || "");

  // Categories
  const categoryStr = product.product_type || "Jewellery";

  // Product Link
  const productLink = product.product_url || "";

  return {
    description: cleanDesc,
    material,
    colour,
    packingSize,
    sku,
    costingAmount,
    listingAmount,
    tagsStr,
    categoryStr,
    productLink
  };
}

export default function ShopifyProductsPage({ initialView = "grid" }) {
  const [products, setProducts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [searchTerm, setSearchTerm] = useState("");
  const [selectedType, setSelectedType] = useState("ALL");
  const [sortBy, setSortBy] = useState("newest"); // newest, price_asc, price_desc, title
  const [storeDomain, setStoreDomain] = useState("");
  const [copiedId, setCopiedId] = useState(null);
  const [viewMode, setViewMode] = useState(initialView); // "grid" or "table"
  const [exporting, setExporting] = useState(false);
  const [exportingPdf, setExportingPdf] = useState(false);

  // PDF Export handler with images
  const exportToPDF = () => {
    if (!filteredProducts.length) return;
    setExportingPdf(true);

    try {
      const dateStr = new Date().toLocaleDateString("en-IN", {
        day: "numeric",
        month: "short",
        year: "numeric"
      });

      const printWindow = window.open("", "_blank");
      if (!printWindow) {
        alert("Please allow popups to export the PDF.");
        setExportingPdf(false);
        return;
      }

      const escapeHtml = (val) =>
        String(val ?? "")
          .replace(/&/g, "&amp;")
          .replace(/</g, "&lt;")
          .replace(/>/g, "&gt;")
          .replace(/"/g, "&quot;")
          .replace(/'/g, "&#39;");
      const safeUrl = (raw) => {
        try {
          const u = new URL(raw);
          return u.protocol === "https:" || u.protocol === "http:" ? u.href : "";
        } catch {
          return "";
        }
      };

      const rowsHtml = filteredProducts
        .map((p, idx) => {
          const attr = extractProductAttributes(p);
          const imgSrc = safeUrl(p.image_url || "");
          const safeLink = safeUrl(attr.productLink || "");
          const imgTag = imgSrc
            ? `<img src="${escapeHtml(imgSrc)}" alt="" style="width: 76px; height: 76px; object-fit: cover; border-radius: 8px; border: 1px solid #d1d5db; display: block; margin: 0 auto;" crossorigin="anonymous" />`
            : `<div style="width: 76px; height: 76px; background: #f3f4f6; border-radius: 8px; display: flex; align-items: center; justify-content: center; font-size: 11px; color: #9ca3af; text-align: center; margin: 0 auto;">No Img</div>`;

          return `
            <tr>
              <td style="text-align: center; color: #6b7280; font-weight: 500;">${idx + 1}</td>
              <td style="text-align: center; vertical-align: middle;">${imgTag}</td>
              <td style="font-weight: 600; color: #111827;">
                <div>${escapeHtml(p.title || "")}</div>
                ${safeLink ? `<a href="${escapeHtml(safeLink)}" target="_blank" rel="noopener noreferrer" style="font-size: 9px; color: #059669; text-decoration: none; word-break: break-all;">View on Store ↗</a>` : ""}
              </td>
              <td style="font-size: 9px; color: #4b5563; max-width: 160px; line-height: 1.3;">
                ${escapeHtml(attr.description ? attr.description.slice(0, 110) + (attr.description.length > 110 ? "..." : "") : "-")}
              </td>
              <td><span style="background: #fef3c7; color: #92400e; padding: 2px 6px; border-radius: 4px; font-weight: 500; font-size: 10px;">${escapeHtml(attr.material)}</span></td>
              <td><span style="background: #eff6ff; color: #1e40af; padding: 2px 6px; border-radius: 4px; font-weight: 500; font-size: 10px;">${escapeHtml(attr.colour)}</span></td>
              <td><span style="background: #ecfdf5; color: #065f46; padding: 2px 6px; border-radius: 4px; font-weight: 500; font-size: 10px;">${escapeHtml(attr.packingSize)}</span></td>
              <td style="font-family: monospace; font-size: 10px; color: #4b5563;">${escapeHtml(attr.sku)}</td>
              <td style="text-align: right; font-weight: 600; color: #4b5563;">₹${parseFloat(attr.costingAmount).toLocaleString("en-IN")}</td>
              <td style="text-align: right; font-weight: 700; color: #047857;">₹${parseFloat(attr.listingAmount).toLocaleString("en-IN")}</td>
              <td style="font-size: 10px; color: #4b5563; max-width: 140px;">${escapeHtml(attr.tagsStr || "-")}</td>
              <td><span style="background: #f3e8ff; color: #6b21a8; padding: 2px 6px; border-radius: 4px; font-weight: 600; font-size: 10px;">${escapeHtml(attr.categoryStr)}</span></td>
            </tr>
          `;
        })
        .join("");

      const docHtml = `
        <!DOCTYPE html>
        <html>
        <head>
          <meta charset="utf-8" />
          <title>Shopify_Products_Listing_${new Date().toISOString().split("T")[0]}</title>
          <style>
            @page {
              size: A4 landscape;
              margin: 10mm 8mm 10mm 8mm;
            }
            body {
              font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
              color: #111827;
              margin: 0;
              padding: 12px;
              font-size: 11px;
              -webkit-print-color-adjust: exact !important;
              print-color-adjust: exact !important;
            }
            .header-bar {
              display: flex;
              align-items: center;
              justify-content: space-between;
              border-bottom: 2px solid #059669;
              padding-bottom: 10px;
              margin-bottom: 12px;
            }
            .brand-title {
              font-size: 18px;
              font-weight: 800;
              color: #111827;
              margin: 0;
            }
            .brand-subtitle {
              font-size: 11px;
              color: #6b7280;
              margin-top: 2px;
            }
            .meta-badge {
              text-align: right;
              font-size: 10px;
              color: #4b5563;
            }
            table {
              width: 100%;
              border-collapse: collapse;
              page-break-inside: auto;
            }
            tr {
              page-break-inside: avoid;
              page-break-after: auto;
            }
            thead {
              display: table-header-group;
            }
            th {
              background-color: #f3f4f6 !important;
              color: #374151;
              font-size: 10px;
              font-weight: 700;
              text-transform: uppercase;
              letter-spacing: 0.04em;
              padding: 8px 6px;
              border-bottom: 1.5px solid #d1d5db;
              text-align: left;
              white-space: nowrap;
            }
            td {
              padding: 6px 6px;
              border-bottom: 1px solid #e5e7eb;
              vertical-align: middle;
            }
            tbody tr:nth-child(even) {
              background-color: #f9fafb !important;
            }
            .footer-info {
              margin-top: 14px;
              font-size: 9px;
              color: #9ca3af;
              text-align: right;
            }
          </style>
        </head>
        <body>
          <div class="header-bar">
            <div>
              <h1 class="brand-title">JWL BILLION — Product Listing Catalog</h1>
              <div class="brand-subtitle">Store: ${escapeHtml(storeDomain || "Configured Store")} &bull; Real-time Live Catalog</div>
            </div>
            <div class="meta-badge">
              <div><strong>Export Date:</strong> ${dateStr}</div>
              <div><strong>Total Items:</strong> ${filteredProducts.length} Products</div>
            </div>
          </div>

          <table>
            <thead>
              <tr>
                <th style="width: 30px; text-align: center;">Sr.</th>
                <th style="width: 85px; text-align: center;">Image</th>
                <th style="min-width: 170px;">Product Name</th>
                <th style="min-width: 140px;">Description</th>
                <th style="min-width: 95px;">Material</th>
                <th style="min-width: 80px;">Colour</th>
                <th style="min-width: 95px;">Packing Size</th>
                <th style="min-width: 85px;">SKU Id</th>
                <th style="text-align: right; min-width: 75px;">Costing</th>
                <th style="text-align: right; min-width: 75px;">Listing</th>
                <th style="min-width: 110px;">Tags</th>
                <th style="min-width: 85px;">Category</th>
              </tr>
            </thead>
            <tbody>
              ${rowsHtml}
            </tbody>
          </table>

          <div class="footer-info">
            Generated from Scalifts WhatsApp CRM &bull; Shopify Live Catalog
          </div>

          <script>
            // Auto-trigger print to Save as PDF once all images are loaded
            window.addEventListener('load', () => {
              setTimeout(() => {
                window.print();
              }, 400);
            });
          </script>
        </body>
        </html>
      `;

      printWindow.document.open();
      printWindow.document.write(docHtml);
      printWindow.document.close();
    } catch (err) {
      console.error("PDF Export error:", err);
      alert("Failed to export PDF: " + (err.message || "Unknown error"));
    } finally {
      setExportingPdf(false);
    }
  };

  const [exportingXlsx, setExportingXlsx] = useState(false);

  // Helper to fetch image buffer
  const fetchImageArrayBuffer = async (url) => {
    try {
      const res = await fetch(url, { mode: "cors" });
      if (!res.ok) return null;
      return await res.arrayBuffer();
    } catch {
      return null;
    }
  };

  // Export to true Excel (.xlsx) with embedded images
  const exportToXLSX = async () => {
    if (!filteredProducts.length) return;
    setExportingXlsx(true);

    try {
      const workbook = new ExcelJS.Workbook();
      workbook.creator = "Scalifts WhatsApp CRM";
      workbook.lastModifiedBy = "Scalifts WhatsApp CRM";
      workbook.created = new Date();
      workbook.modified = new Date();

      const worksheet = workbook.addWorksheet("Product Listings", {
        views: [{ state: "frozen", ySplit: 1 }]
      });

      // Columns definition
      worksheet.columns = [
        { header: "Sr No.", key: "sr_no", width: 8 },
        { header: "Image", key: "image", width: 22 },
        { header: "Product Name", key: "title", width: 34 },
        { header: "Product Description", key: "description", width: 38 },
        { header: "Product Material", key: "material", width: 22 },
        { header: "Product Colour", key: "colour", width: 18 },
        { header: "Packing Size", key: "packing_size", width: 22 },
        { header: "SKU Ids.", key: "sku", width: 18 },
        { header: "Costing Amount", key: "costing", width: 16 },
        { header: "Listing Amount", key: "listing", width: 16 },
        { header: "Product Link", key: "link", width: 32 },
        { header: "Tags", key: "tags", width: 24 },
        { header: "Categories", key: "category", width: 18 }
      ];

      // Style header row
      const headerRow = worksheet.getRow(1);
      headerRow.height = 28;
      headerRow.eachCell((cell) => {
        cell.font = { bold: true, color: { argb: "FFFFFFFF" }, size: 10 };
        cell.fill = {
          type: "pattern",
          pattern: "solid",
          fgColor: { argb: "FF065F46" } // Emerald green
        };
        cell.alignment = { vertical: "middle", horizontal: "center", wrapText: true };
        cell.border = {
          top: { style: "thin", color: { argb: "FFD1D5DB" } },
          left: { style: "thin", color: { argb: "FFD1D5DB" } },
          bottom: { style: "medium", color: { argb: "FF047857" } },
          right: { style: "thin", color: { argb: "FFD1D5DB" } }
        };
      });

      // Populate rows and embed images
      for (let i = 0; i < filteredProducts.length; i++) {
        const p = filteredProducts[i];
        const attr = extractProductAttributes(p);
        const rowIndex = i + 2; // header is row 1

        const row = worksheet.addRow({
          sr_no: i + 1,
          image: "", // placeholder for image
          title: p.title || "",
          description: attr.description || "-",
          material: attr.material || "-",
          colour: attr.colour || "-",
          packing_size: attr.packingSize || "-",
          sku: attr.sku || "-",
          costing: parseFloat(attr.costingAmount) || 0,
          listing: parseFloat(attr.listingAmount) || 0,
          link: attr.productLink || "",
          tags: attr.tagsStr || "-",
          category: attr.categoryStr || "-"
        });

        row.height = 80; // Room for larger image thumbnail

        // Styling cells
        row.eachCell({ includeEmpty: true }, (cell, colNumber) => {
          cell.alignment = { vertical: "middle", wrapText: true };
          cell.font = { size: 9, color: { argb: "FF1F2937" } };
          cell.border = {
            bottom: { style: "thin", color: { argb: "FFE5E7EB" } },
            right: { style: "thin", color: { argb: "FFE5E7EB" } }
          };

          // Currency formatting
          if (colNumber === 9 || colNumber === 10) {
            cell.numFmt = "₹#,##0.00";
            cell.alignment = { vertical: "middle", horizontal: "right" };
            if (colNumber === 10) {
              cell.font = { bold: true, color: { argb: "FF047857" } };
            }
          }
          if (colNumber === 1) {
            cell.alignment = { vertical: "middle", horizontal: "center" };
            cell.font = { bold: true, color: { argb: "FF6B7280" } };
          }
          if (colNumber === 8) {
            cell.font = { name: "Courier New", size: 9 };
          }
        });

        // Embed image if available
        if (p.image_url) {
          const buffer = await fetchImageArrayBuffer(p.image_url);
          if (buffer) {
            try {
              const extension = p.image_url.includes(".png") ? "png" : "jpeg";
              const imageId = workbook.addImage({
                buffer: buffer,
                extension: extension
              });

              // Bounding box: Column B (col 1 in 0-index), row index (0-index)
              worksheet.addImage(imageId, {
                tl: { col: 1.1, row: rowIndex - 1 + 0.08 },
                ext: { width: 75, height: 75 },
                editAs: "oneCell"
              });
            } catch (imgErr) {
              console.warn("Failed to embed image for row", rowIndex, imgErr);
            }
          }
        }
      }

      // Generate binary and trigger browser download
      const buffer = await workbook.xlsx.writeBuffer();
      const blob = new Blob([buffer], {
        type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
      });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      const dateStr = new Date().toISOString().split("T")[0];
      link.href = url;
      link.download = `shopify_products_listing_${dateStr}.xlsx`;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);
    } catch (err) {
      console.error("XLSX Export error:", err);
      alert("Failed to export Excel file: " + (err.message || "Unknown error"));
    } finally {
      setExportingXlsx(false);
    }
  };

  useEffect(() => {
    setViewMode(initialView);
  }, [initialView]);

  const fetchProducts = async () => {
    setLoading(true);
    setError(null);
    try {
      const token = localStorage.getItem("token");
      const res = await axios.get("/api/shopify/products?limit=250", {
        headers: token ? { Authorization: `Bearer ${token}` } : {}
      });
      if (res.data?.status === "success") {
        setProducts(res.data.products || []);
        setStoreDomain(res.data.store_domain || "");
      } else {
        setError(res.data?.error || "Failed to fetch products from Shopify.");
      }
    } catch (err) {
      setError(err.response?.data?.detail || err.message || "Failed to connect to Shopify API.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchProducts();
  }, []);

  // Compute unique product types for filtering
  const productTypes = useMemo(() => {
    const set = new Set();
    products.forEach((p) => {
      if (p.product_type) set.add(p.product_type);
    });
    return ["ALL", ...Array.from(set).sort()];
  }, [products]);

  // Filtered & Sorted Products
  const filteredProducts = useMemo(() => {
    return products
      .filter((p) => {
        const matchesSearch =
          !searchTerm ||
          p.title?.toLowerCase().includes(searchTerm.toLowerCase()) ||
          p.vendor?.toLowerCase().includes(searchTerm.toLowerCase()) ||
          (p.tags && p.tags.some((t) => t.toLowerCase().includes(searchTerm.toLowerCase())));

        const matchesType =
          selectedType === "ALL" || p.product_type === selectedType;

        return matchesSearch && matchesType;
      })
      .sort((a, b) => {
        if (sortBy === "price_asc") {
          return parseFloat(a.price || 0) - parseFloat(b.price || 0);
        }
        if (sortBy === "price_desc") {
          return parseFloat(b.price || 0) - parseFloat(a.price || 0);
        }
        if (sortBy === "title") {
          return (a.title || "").localeCompare(b.title || "");
        }
        // newest
        return new Date(b.created_at || 0) - new Date(a.created_at || 0);
      });
  }, [products, searchTerm, selectedType, sortBy]);

  const copyToClipboard = (text, id) => {
    navigator.clipboard.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  // CSV Export handler
  const exportToCSV = () => {
    if (!filteredProducts.length) return;
    setExporting(true);
    try {
      const headers = [
        "Sr No.",
        "product name",
        "product description",
        "product material",
        "product colour",
        "packing size",
        "SKU Ids.",
        "Costing Amount",
        "Listing Amount",
        "Product link",
        "tags",
        "Categories"
      ];

      const csvRows = [headers.join(",")];

      filteredProducts.forEach((p, idx) => {
        const attr = extractProductAttributes(p);

        // Escape CSV field (escape internal double quotes and wrap in quotes)
        const escapeCell = (val) => {
          if (val === null || val === undefined) return '""';
          const str = String(val).replace(/"/g, '""');
          return `"${str}"`;
        };

        const row = [
          idx + 1,
          escapeCell(p.title || ""),
          escapeCell(attr.description),
          escapeCell(attr.material),
          escapeCell(attr.colour),
          escapeCell(attr.packingSize),
          escapeCell(attr.sku),
          escapeCell(attr.costingAmount),
          escapeCell(attr.listingAmount),
          escapeCell(attr.productLink),
          escapeCell(attr.tagsStr),
          escapeCell(attr.categoryStr)
        ];

        csvRows.push(row.join(","));
      });

      const csvContent = "\uFEFF" + csvRows.join("\r\n"); // UTF-8 BOM for Excel compatibility
      const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      const dateStr = new Date().toISOString().split("T")[0];
      link.setAttribute("href", url);
      link.setAttribute("download", `shopify_products_listing_${dateStr}.csv`);
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);
    } catch (err) {
      console.error("CSV Export failed:", err);
      alert("Failed to export CSV: " + (err.message || "Unknown error"));
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header Banner */}
      <div className="bg-white rounded-2xl p-6 border border-gray-100 shadow-xs flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <div className="w-12 h-12 rounded-xl bg-gradient-to-br from-emerald-500 to-teal-600 text-white flex items-center justify-center shadow-sm">
              <ShoppingBag className="w-6 h-6" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-xl font-bold text-gray-900">
                  {viewMode === "table" ? "Shopify Products Listing" : "Shopify Live Catalog"}
                </h1>
                <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-emerald-100 text-emerald-800 flex items-center gap-1">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse"></span>
                  Live Sync
                </span>
                <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-gray-100 text-gray-700">
                  {filteredProducts.length} items
                </span>
              </div>
              <p className="text-xs text-gray-500 mt-0.5">
                Real-time products fetched directly from{" "}
                <span className="font-semibold text-gray-700">{storeDomain || "Shopify Store"}</span>.
                Zero local database storage.
              </p>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {/* View Toggle */}
          <div className="flex items-center bg-gray-100 p-1 rounded-xl border border-gray-200">
            <button
              type="button"
              onClick={() => setViewMode("grid")}
              className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg transition ${viewMode === "grid"
                ? "bg-white text-gray-900 shadow-xs"
                : "text-gray-500 hover:text-gray-900"
                }`}
              title="Grid Catalog View"
            >
              <GridIcon className="w-3.5 h-3.5" />
              <span>Catalog</span>
            </button>
            <button
              type="button"
              onClick={() => setViewMode("table")}
              className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg transition ${viewMode === "table"
                ? "bg-white text-emerald-700 shadow-xs"
                : "text-gray-500 hover:text-gray-900"
                }`}
              title="Tabular Listing View"
            >
              <TableIcon className="w-3.5 h-3.5" />
              <span>Listing</span>
            </button>
          </div>

          {/* Export Buttons */}
          <button
            type="button"
            onClick={exportToXLSX}
            disabled={loading || filteredProducts.length === 0 || exportingXlsx}
            className="flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold text-emerald-800 bg-emerald-100 hover:bg-emerald-200 border border-emerald-300 rounded-xl transition cursor-pointer disabled:opacity-50 shadow-xs"
            title="Export products with images embedded to Excel (.xlsx)"
          >
            <FileSpreadsheet className="w-3.5 h-3.5 text-emerald-700" />
            <span>{exportingXlsx ? "Generating Excel..." : "Export Excel (.xlsx)"}</span>
          </button>

          <button
            type="button"
            onClick={exportToPDF}
            disabled={loading || filteredProducts.length === 0 || exportingPdf}
            className="flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold text-rose-700 bg-rose-50 hover:bg-rose-100 border border-rose-200 rounded-xl transition cursor-pointer disabled:opacity-50 shadow-xs"
            title="Export products with images to PDF catalog"
          >
            <Printer className="w-3.5 h-3.5" />
            <span>{exportingPdf ? "Generating PDF..." : "Export PDF"}</span>
          </button>

          <button
            type="button"
            onClick={exportToCSV}
            disabled={loading || filteredProducts.length === 0 || exporting}
            className="flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold text-gray-700 bg-gray-50 hover:bg-gray-100 border border-gray-200 rounded-xl transition cursor-pointer disabled:opacity-50 shadow-xs"
            title="Export products to CSV file"
          >
            <Download className="w-3.5 h-3.5" />
            <span>{exporting ? "Exporting..." : "Export CSV"}</span>
          </button>

          <button
            type="button"
            onClick={fetchProducts}
            disabled={loading}
            className="flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold text-gray-700 bg-gray-50 hover:bg-gray-100 border border-gray-200 rounded-xl transition cursor-pointer disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin text-emerald-600" : ""}`} />
            <span>Refresh</span>
          </button>

          {storeDomain && (
            <a
              href={`https://${storeDomain}`}
              target="_blank"
              rel="noreferrer"
              className="flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold text-white bg-emerald-600 hover:bg-emerald-700 rounded-xl transition shadow-xs"
            >
              <Store className="w-3.5 h-3.5" />
              <span>Visit Store</span>
              <ExternalLink className="w-3 h-3 ml-0.5 opacity-80" />
            </a>
          )}
        </div>
      </div>

      {/* Filters and Search Bar */}
      <div className="bg-white rounded-2xl p-4 border border-gray-100 shadow-xs flex flex-col md:flex-row gap-3 items-center justify-between">
        <div className="relative w-full md:w-96">
          <Search className="w-4 h-4 text-gray-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            placeholder="Search products by title, vendor, or tag..."
            className="w-full pl-10 pr-4 py-2 text-sm bg-gray-50 border border-gray-200 rounded-xl focus:outline-none focus:border-emerald-500 focus:bg-white transition"
          />
        </div>

        <div className="flex items-center gap-3 w-full md:w-auto">
          {/* Category Filter */}
          <div className="flex items-center gap-1.5 text-xs text-gray-500">
            <Filter className="w-3.5 h-3.5" />
            <select
              value={selectedType}
              onChange={(e) => setSelectedType(e.target.value)}
              className="bg-gray-50 border border-gray-200 text-gray-700 rounded-lg px-2.5 py-1.5 text-xs font-medium focus:outline-none focus:border-emerald-500"
            >
              {productTypes.map((type) => (
                <option key={type} value={type}>
                  {type === "ALL" ? "All Categories" : type}
                </option>
              ))}
            </select>
          </div>

          {/* Sort By */}
          <div className="flex items-center gap-1.5 text-xs text-gray-500">
            <ArrowUpDown className="w-3.5 h-3.5" />
            <select
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value)}
              className="bg-gray-50 border border-gray-200 text-gray-700 rounded-lg px-2.5 py-1.5 text-xs font-medium focus:outline-none focus:border-emerald-500"
            >
              <option value="newest">Newest First</option>
              <option value="price_asc">Price: Low to High</option>
              <option value="price_desc">Price: High to Low</option>
              <option value="title">Alphabetical (A-Z)</option>
            </select>
          </div>

          <span className="text-xs text-gray-400 pl-2 border-l border-gray-200">
            {filteredProducts.length} items
          </span>
        </div>
      </div>

      {/* Error state */}
      {error && (
        <div className="p-4 bg-rose-50 border border-rose-200 rounded-2xl text-rose-800 text-sm flex items-center gap-3">
          <XCircle className="w-5 h-5 text-rose-600 shrink-0" />
          <div>
            <p className="font-semibold">Unable to load Shopify products</p>
            <p className="text-xs text-rose-700 mt-0.5">{error}</p>
          </div>
        </div>
      )}

      {/* Loading Skeleton */}
      {loading ? (
        viewMode === "table" ? (
          <div className="bg-white rounded-2xl border border-gray-100 p-6 shadow-xs animate-pulse space-y-4">
            <div className="h-6 bg-gray-200 rounded w-1/4" />
            <div className="space-y-2">
              {[...Array(6)].map((_, i) => (
                <div key={i} className="h-10 bg-gray-100 rounded w-full" />
              ))}
            </div>
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-5">
            {Array.from({ length: 8 }).map((_, idx) => (
              <div key={idx} className="bg-white rounded-2xl border border-gray-100 overflow-hidden shadow-xs animate-pulse">
                <div className="w-full h-52 bg-gray-200" />
                <div className="p-4 space-y-3">
                  <div className="h-4 bg-gray-200 rounded w-3/4" />
                  <div className="h-3 bg-gray-100 rounded w-1/2" />
                  <div className="h-5 bg-gray-200 rounded w-1/3 pt-2" />
                </div>
              </div>
            ))}
          </div>
        )
      ) : filteredProducts.length === 0 ? (
        <div className="bg-white rounded-2xl border border-gray-100 p-12 text-center shadow-xs">
          <div className="w-16 h-16 rounded-full bg-gray-100 text-gray-400 flex items-center justify-center mx-auto mb-3">
            <ShoppingBag className="w-8 h-8" />
          </div>
          <h3 className="text-base font-bold text-gray-800">No products match your criteria</h3>
          <p className="text-xs text-gray-500 mt-1 max-w-sm mx-auto">
            Try adjusting your search keywords or clearing the category filter.
          </p>
        </div>
      ) : viewMode === "table" ? (
        /* Tabular Listing View matching requested columns */
        <div className="bg-white rounded-2xl border border-gray-200 shadow-xs overflow-hidden">
          <div className="p-4 border-b border-gray-100 flex items-center justify-between bg-gray-50/60">
            <div className="flex items-center gap-2">
              <FileSpreadsheet className="w-4 h-4 text-emerald-600" />
              <h2 className="text-sm font-bold text-gray-800">Product Listing Table</h2>
            </div>
            <div className="flex items-center gap-2">
              <button
                onClick={exportToXLSX}
                disabled={exportingXlsx || filteredProducts.length === 0}
                className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-emerald-800 bg-emerald-100 hover:bg-emerald-200 border border-emerald-300 rounded-lg transition"
                title="Export with images to Excel (.xlsx)"
              >
                <FileSpreadsheet className="w-3.5 h-3.5 text-emerald-700" />
                <span>Export Excel</span>
              </button>
              <button
                onClick={exportToPDF}
                disabled={exportingPdf || filteredProducts.length === 0}
                className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-rose-700 bg-rose-50 hover:bg-rose-100 border border-rose-200 rounded-lg transition"
                title="Export with images to PDF"
              >
                <Printer className="w-3.5 h-3.5" />
                <span>Export PDF</span>
              </button>
              <button
                onClick={exportToCSV}
                disabled={exporting || filteredProducts.length === 0}
                className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-gray-700 bg-gray-50 hover:bg-gray-100 border border-gray-200 rounded-lg transition"
              >
                <Download className="w-3.5 h-3.5" />
                <span>Export CSV</span>
              </button>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-gray-100/80 text-gray-700 border-b border-gray-200 uppercase font-semibold text-[11px] tracking-wider whitespace-nowrap">
                  <th className="py-3 px-3 w-14 text-center">Sr No.</th>
                  <th className="py-3 px-4 min-w-[220px]">Product Name</th>
                  <th className="py-3 px-3 min-w-[180px]">Product Description</th>
                  <th className="py-3 px-3 min-w-[140px]">Product Material</th>
                  <th className="py-3 px-3 min-w-[120px]">Product Colour</th>
                  <th className="py-3 px-3 min-w-[140px]">Packing Size</th>
                  <th className="py-3 px-3 min-w-[130px]">SKU Ids.</th>
                  <th className="py-3 px-3 min-w-[110px] text-right">Costing Amount</th>
                  <th className="py-3 px-3 min-w-[110px] text-right">Listing Amount</th>
                  <th className="py-3 px-3 min-w-[130px] text-center">Product Link</th>
                  <th className="py-3 px-4 min-w-[160px]">Tags</th>
                  <th className="py-3 px-3 min-w-[130px]">Categories</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {filteredProducts.map((p, idx) => {
                  const attr = extractProductAttributes(p);
                  const isCopied = copiedId === p.id;
                  return (
                    <tr
                      key={p.id || idx}
                      className="hover:bg-emerald-50/30 transition-colors duration-150"
                    >
                      {/* 1. Sr No. */}
                      <td className="py-3 px-3 text-center font-medium text-gray-500">
                        {idx + 1}
                      </td>

                      {/* 2. Product Name */}
                      <td className="py-3 px-4 font-semibold text-gray-900">
                        <div className="flex items-center gap-2.5">
                          {p.image_url ? (
                            <img
                              src={p.image_url}
                              alt=""
                              className="w-8 h-8 rounded-lg object-cover shrink-0 border border-gray-200"
                              loading="lazy"
                            />
                          ) : (
                            <div className="w-8 h-8 rounded-lg bg-gray-100 shrink-0 flex items-center justify-center text-gray-400">
                              <ShoppingBag className="w-4 h-4" />
                            </div>
                          )}
                          <span className="line-clamp-2" title={p.title}>
                            {p.title}
                          </span>
                        </div>
                      </td>

                      {/* Product Description */}
                      <td className="py-3 px-3 text-gray-600 max-w-[220px]">
                        <p className="line-clamp-2 text-[11px] leading-relaxed text-gray-600" title={attr.description}>
                          {attr.description || "-"}
                        </p>
                      </td>

                      {/* 3. Product Material */}
                      <td className="py-3 px-3 text-gray-700">
                        <span className="px-2 py-0.5 rounded-md bg-amber-50 text-amber-900 border border-amber-200/60 font-medium">
                          {attr.material}
                        </span>
                      </td>

                      {/* 4. Product Colour */}
                      <td className="py-3 px-3 text-gray-700">
                        <span className="px-2 py-0.5 rounded-md bg-blue-50 text-blue-900 border border-blue-200/60 font-medium">
                          {attr.colour}
                        </span>
                      </td>

                      {/* Packing Size */}
                      <td className="py-3 px-3 text-gray-700">
                        <span className="px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-900 border border-emerald-200/60 font-medium text-[11px]">
                          {attr.packingSize}
                        </span>
                      </td>

                      {/* 5. SKU Ids. */}
                      <td className="py-3 px-3 font-mono text-[11px] text-gray-600">
                        <span className="px-1.5 py-0.5 bg-gray-100 rounded border border-gray-200 font-semibold">
                          {attr.sku}
                        </span>
                      </td>

                      {/* 6. Costing Amount */}
                      <td className="py-3 px-3 text-right font-bold text-gray-700">
                        ₹{parseFloat(attr.costingAmount).toLocaleString("en-IN")}
                      </td>

                      {/* 7. Listing Amount */}
                      <td className="py-3 px-3 text-right font-extrabold text-emerald-700">
                        ₹{parseFloat(attr.listingAmount).toLocaleString("en-IN")}
                      </td>

                      {/* 8. Product Link */}
                      <td className="py-3 px-3 text-center">
                        {attr.productLink ? (
                          <div className="flex items-center justify-center gap-1.5">
                            <button
                              type="button"
                              onClick={() => copyToClipboard(attr.productLink, p.id)}
                              className="p-1 text-gray-500 hover:text-emerald-700 hover:bg-emerald-50 rounded border border-gray-200 transition"
                              title="Copy Product Link"
                            >
                              {isCopied ? (
                                <Check className="w-3.5 h-3.5 text-emerald-600" />
                              ) : (
                                <Copy className="w-3.5 h-3.5" />
                              )}
                            </button>
                            <a
                              href={attr.productLink}
                              target="_blank"
                              rel="noreferrer"
                              className="p-1 text-gray-500 hover:text-emerald-700 hover:bg-emerald-50 rounded border border-gray-200 transition"
                              title="Open Product Page"
                            >
                              <ExternalLink className="w-3.5 h-3.5" />
                            </a>
                          </div>
                        ) : (
                          <span className="text-gray-400">-</span>
                        )}
                      </td>

                      {/* 9. Tags */}
                      <td className="py-3 px-4 text-gray-600">
                        {p.tags && p.tags.length > 0 ? (
                          <div className="flex flex-wrap gap-1 max-w-xs">
                            {p.tags.slice(0, 2).map((t, i) => (
                              <span
                                key={i}
                                className="text-[10px] bg-gray-50 text-gray-600 px-1.5 py-0.5 rounded border border-gray-200"
                              >
                                #{t}
                              </span>
                            ))}
                            {p.tags.length > 2 && (
                              <span className="text-[10px] text-gray-400">
                                +{p.tags.length - 2}
                              </span>
                            )}
                          </div>
                        ) : (
                          <span className="text-gray-400">-</span>
                        )}
                      </td>

                      {/* 10. Categories */}
                      <td className="py-3 px-3 text-gray-800">
                        <span className="px-2 py-0.5 rounded-md bg-purple-50 text-purple-900 border border-purple-200/60 font-semibold text-[10px]">
                          {attr.categoryStr}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        /* Products Grid Catalog */
        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-5">
          {filteredProducts.map((p) => {
            const isCopied = copiedId === p.id;
            return (
              <div
                key={p.id}
                className="group bg-white rounded-2xl border border-gray-100 hover:border-emerald-200 hover:shadow-md transition-all duration-200 overflow-hidden flex flex-col justify-between"
              >
                <div>
                  {/* Product Image */}
                  <div className="relative w-full h-56 bg-gray-50 overflow-hidden">
                    {p.image_url ? (
                      <img
                        src={p.image_url}
                        alt={p.title}
                        className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-300"
                        loading="lazy"
                      />
                    ) : (
                      <div className="w-full h-full flex flex-col items-center justify-center text-gray-300">
                        <ShoppingBag className="w-12 h-12 stroke-[1.5]" />
                        <span className="text-[11px] mt-1 text-gray-400">No Image</span>
                      </div>
                    )}

                    {/* Badge: Category / Type */}
                    {p.product_type && (
                      <span className="absolute top-3 left-3 bg-white/90 backdrop-blur-xs text-gray-700 font-semibold text-[10px] px-2.5 py-1 rounded-full shadow-xs border border-gray-200/50">
                        {p.product_type}
                      </span>
                    )}

                    {/* Stock status indicator */}
                    <span
                      className={`absolute top-3 right-3 text-[10px] font-bold px-2 py-0.5 rounded-full shadow-xs flex items-center gap-1 ${p.available
                        ? "bg-emerald-500 text-white"
                        : "bg-gray-700 text-white"
                        }`}
                    >
                      <span className="w-1.5 h-1.5 rounded-full bg-white"></span>
                      {p.available ? "In Stock" : "Sold Out"}
                    </span>
                  </div>

                  {/* Details */}
                  <div className="p-4">
                    <p className="text-[11px] font-semibold text-emerald-700 uppercase tracking-wider mb-1">
                      {p.vendor || "JWL Billion"}
                    </p>
                    <h3
                      className="text-sm font-bold text-gray-900 line-clamp-2 leading-snug group-hover:text-emerald-700 transition"
                      title={p.title}
                    >
                      {p.title}
                    </h3>

                    {/* Price and Compare Price */}
                    <div className="flex items-baseline gap-2 mt-2.5">
                      <span className="text-lg font-black text-gray-900">
                        ₹{parseFloat(p.price || 0).toLocaleString("en-IN")}
                      </span>
                      {p.compare_at_price && parseFloat(p.compare_at_price) > parseFloat(p.price) && (
                        <span className="text-xs text-gray-400 line-through">
                          ₹{parseFloat(p.compare_at_price).toLocaleString("en-IN")}
                        </span>
                      )}
                    </div>

                    {/* Tags preview */}
                    {p.tags && p.tags.length > 0 && (
                      <div className="flex flex-wrap gap-1 mt-3">
                        {p.tags.slice(0, 3).map((tag, i) => (
                          <span
                            key={i}
                            className="text-[10px] bg-gray-50 text-gray-600 px-2 py-0.5 rounded-md border border-gray-100"
                          >
                            #{tag}
                          </span>
                        ))}
                        {p.tags.length > 3 && (
                          <span className="text-[10px] text-gray-400 self-center">
                            +{p.tags.length - 3}
                          </span>
                        )}
                      </div>
                    )}
                  </div>
                </div>

                {/* Bottom Actions: Copy Link & Open in Store */}
                <div className="px-4 pb-4 pt-2 border-t border-gray-50 flex items-center justify-between gap-2">
                  {p.product_url && (
                    <button
                      type="button"
                      onClick={() => copyToClipboard(p.product_url, p.id)}
                      className="flex-1 flex items-center justify-center gap-1.5 py-1.5 text-xs font-semibold text-gray-700 bg-gray-50 hover:bg-emerald-50 hover:text-emerald-700 border border-gray-200 rounded-lg transition"
                      title="Copy direct product link to paste in WhatsApp chat"
                    >
                      {isCopied ? (
                        <>
                          <Check className="w-3.5 h-3.5 text-emerald-600" />
                          <span className="text-emerald-700">Copied!</span>
                        </>
                      ) : (
                        <>
                          <Copy className="w-3.5 h-3.5 text-gray-500" />
                          <span>Copy Link</span>
                        </>
                      )}
                    </button>
                  )}

                  {p.product_url && (
                    <a
                      href={p.product_url}
                      target="_blank"
                      rel="noreferrer"
                      className="p-1.5 text-gray-400 hover:text-emerald-600 hover:bg-emerald-50 rounded-lg border border-gray-200 transition"
                      title="View product page on Shopify website"
                    >
                      <ExternalLink className="w-4 h-4" />
                    </a>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
