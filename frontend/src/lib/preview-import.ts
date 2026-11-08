/**
 * Temporary, browser-only preview of a products spreadsheet.
 *
 * This is NOT the Phase 1 importer: nothing is uploaded, validated by the
 * backend, or saved anywhere. The file is parsed in the browser so the demo
 * table can show real rows, and the result disappears on refresh. Delete this
 * module once the Phase 1 import exists.
 */

export type PreviewCell = string | number | boolean | Date | null | undefined;

export interface PreviewProduct {
  id: number;
  name: string;
  brand: string | null;
  category: string | null;
  price: number | null;
  currency: string | null;
  productUrl: string | null;
  updatedAt: string | null;
  notes: string[];
}

export interface RejectedRow {
  row: number;
  reason: string;
}

export interface PreviewResult {
  fileName: string;
  products: PreviewProduct[];
  rejected: RejectedRow[];
  detectedColumns: string[];
  missingColumns: string[];
  truncated: boolean;
}

type Field =
  | "name"
  | "brand"
  | "category"
  | "price"
  | "currency"
  | "productUrl"
  | "updatedAt";

const FIELD_LABEL: Record<Field, string> = {
  name: "اسم المنتج",
  brand: "البراند",
  category: "الفئة",
  price: "السعر",
  currency: "العملة",
  productUrl: "رابط المنتج",
  updatedAt: "آخر تحديث",
};

const COLUMN_ALIASES: Record<Field, string[]> = {
  name: [
    "name",
    "product name",
    "product",
    "title",
    "اسم",
    "الاسم",
    "اسم المنتج",
    "المنتج",
    "مسمى المنتج",
  ],
  brand: [
    "brand",
    "brand name",
    "براند",
    "البراند",
    "الماركة",
    "ماركة",
    "العلامة التجارية",
  ],
  category: [
    "category",
    "قسم",
    "القسم",
    "الفئة",
    "فئة",
    "التصنيف",
    "نوع المنتج",
  ],
  price: [
    "price",
    "سعر",
    "السعر",
    "سعر البيع",
    "سعر المنتج",
    "cost",
    "amount",
  ],
  currency: ["currency", "عملة", "العملة", "العملة الافتراضية"],
  productUrl: [
    "url",
    "product url",
    "link",
    "product link",
    "رابط",
    "الرابط",
    "رابط المنتج",
  ],
  updatedAt: [
    "updated at",
    "last updated",
    "update date",
    "آخر تحديث",
    "تاريخ التحديث",
  ],
};

export const PREVIEW_ROW_LIMIT = 500;

function normalizeHeader(value: PreviewCell): string {
  return String(value ?? "")
    .trim()
    .toLowerCase()
    .replace(/[_\-/\\]+/g, " ")
    .replace(/\s+/g, " ");
}

const NORMALIZED_ALIASES = Object.fromEntries(
  Object.entries(COLUMN_ALIASES).map(([field, aliases]) => [
    field,
    aliases.map(normalizeHeader),
  ]),
) as Record<Field, string[]>;

function matchField(header: string): Field | null {
  for (const [field, aliases] of Object.entries(NORMALIZED_ALIASES)) {
    if (aliases.includes(header)) {
      return field as Field;
    }
  }

  // Fallback for decorated headers such as "Product Name (EN)".
  for (const [field, aliases] of Object.entries(NORMALIZED_ALIASES)) {
    if (
      aliases.some(
        (alias) => alias.length >= 4 && header.includes(alias),
      )
    ) {
      return field as Field;
    }
  }

  return null;
}

const ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩";
const PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹";

function toAsciiDigits(value: string): string {
  return value.replace(/[٠-٩۰-۹]/g, (digit) => {
    const arabic = ARABIC_DIGITS.indexOf(digit);
    return String(arabic >= 0 ? arabic : PERSIAN_DIGITS.indexOf(digit));
  });
}

function parsePrice(value: PreviewCell): { price: number | null; invalid: boolean } {
  if (value === null || value === undefined || value === "") {
    return { price: null, invalid: false };
  }

  if (typeof value === "number") {
    return Number.isFinite(value)
      ? { price: value, invalid: false }
      : { price: null, invalid: true };
  }

  if (typeof value === "boolean") {
    return { price: null, invalid: true };
  }

  const cleaned = toAsciiDigits(String(value))
    .replace(/,/g, "")
    .replace(/[^\d.\-]/g, "");

  if (!cleaned || cleaned === "-" || cleaned === ".") {
    return { price: null, invalid: true };
  }

  const parsed = Number(cleaned);

  if (!Number.isFinite(parsed) || parsed < 0) {
    return { price: null, invalid: true };
  }

  return { price: parsed, invalid: false };
}

function parseText(value: PreviewCell): string | null {
  if (value === null || value === undefined) {
    return null;
  }

  if (value instanceof Date) {
    return value.toISOString().slice(0, 10);
  }

  const text = String(value).trim();
  return text ? text : null;
}

function parseUrl(value: PreviewCell): {
  productUrl: string | null;
  invalid: boolean;
} {
  const text = parseText(value);

  if (!text) {
    return { productUrl: null, invalid: false };
  }

  const withoutProtocol = text.replace(/^https?:\/\//i, "").replace(/\/+$/, "");

  if (!withoutProtocol.includes(".")) {
    return { productUrl: null, invalid: true };
  }

  return { productUrl: withoutProtocol, invalid: false };
}

export class PreviewImportError extends Error {}

export function parseProductRows(
  rows: PreviewCell[][],
  fileName: string,
): PreviewResult {
  const headerIndex = rows
    .slice(0, 5)
    .findIndex(
      (row) => row.filter((cell) => matchField(normalizeHeader(cell))).length >= 2,
    );

  if (headerIndex === -1) {
    throw new PreviewImportError(
      "مش لاقي صف عناوين فيه عمودين معروفين على الأقل (زي اسم المنتج والسعر).",
    );
  }

  const headerRow = rows[headerIndex];
  const columns: Partial<Record<Field, number>> = {};

  headerRow.forEach((cell, index) => {
    const field = matchField(normalizeHeader(cell));

    if (field && columns[field] === undefined) {
      columns[field] = index;
    }
  });

  if (columns.name === undefined) {
    throw new PreviewImportError(
      "الملف مفيهوش عمود لاسم المنتج (اسم / name / المنتج)، فمش ممكن أعرض صفوف.",
    );
  }

  const detectedColumns = (Object.keys(columns) as Field[]).map(
    (field) => FIELD_LABEL[field],
  );
  const missingColumns = (Object.keys(FIELD_LABEL) as Field[])
    .filter((field) => columns[field] === undefined)
    .map((field) => FIELD_LABEL[field]);

  const dataRows = rows.slice(headerIndex + 1);
  const limitedRows = dataRows.slice(0, PREVIEW_ROW_LIMIT);
  const products: PreviewProduct[] = [];
  const rejected: RejectedRow[] = [];
  const seenNames = new Set<string>();

  limitedRows.forEach((row, index) => {
    const rowNumber = headerIndex + index + 2;
    const isEmpty = row.every(
      (cell) => cell === null || cell === undefined || String(cell).trim() === "",
    );

    if (isEmpty) {
      return;
    }

    const name = parseText(columns.name !== undefined ? row[columns.name] : null);

    if (!name) {
      rejected.push({ row: rowNumber, reason: "اسم المنتج ناقص" });
      return;
    }

    const nameKey = name.toLowerCase();

    if (seenNames.has(nameKey)) {
      rejected.push({ row: rowNumber, reason: "اسم مكرر مع صف سابق" });
      return;
    }

    seenNames.add(nameKey);

    const notes: string[] = [];
    const { price, invalid: invalidPrice } = parsePrice(
      columns.price !== undefined ? row[columns.price] : null,
    );
    const { productUrl, invalid: invalidUrl } = parseUrl(
      columns.productUrl !== undefined ? row[columns.productUrl] : null,
    );

    if (invalidPrice) {
      notes.push("السعر مش رقم");
    }

    if (invalidUrl) {
      notes.push("رابط المنتج غير صالح");
    }

    const currencyText = parseText(
      columns.currency !== undefined ? row[columns.currency] : null,
    );

    products.push({
      id: products.length + 1,
      name,
      brand: parseText(columns.brand !== undefined ? row[columns.brand] : null),
      category: parseText(
        columns.category !== undefined ? row[columns.category] : null,
      ),
      price,
      currency: currencyText ? currencyText.toUpperCase() : null,
      productUrl,
      updatedAt: parseText(
        columns.updatedAt !== undefined ? row[columns.updatedAt] : null,
      ),
      notes,
    });
  });

  return {
    fileName,
    products,
    rejected,
    detectedColumns,
    missingColumns,
    truncated: dataRows.length > PREVIEW_ROW_LIMIT,
  };
}

export async function readPreviewFile(file: File): Promise<PreviewResult> {
  const { default: readXlsxFile } = await import("read-excel-file/browser");

  let sheets;

  try {
    sheets = await readXlsxFile(file);
  } catch {
    throw new PreviewImportError(
      "الملف مش xlsx سليم أو صيغته مش مدعومة. جرّب تصديره من Excel تاني.",
    );
  }

  const firstSheet = sheets[0];

  if (!firstSheet || firstSheet.data.length === 0) {
    throw new PreviewImportError("الملف مفيهوش أي بيانات.");
  }

  return parseProductRows(
    firstSheet.data as PreviewCell[][],
    file.name,
  );
}
