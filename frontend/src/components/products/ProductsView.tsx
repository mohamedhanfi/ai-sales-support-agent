"use client";

import { useMemo, useState } from "react";

import { SearchIcon } from "@/components/icons";
import { useDemoData } from "@/lib/demo-context";
import {
  PreviewImportError,
  readPreviewFile,
  type PreviewResult,
} from "@/lib/preview-import";

function Missing() {
  return <span className="text-muted">غير متاح</span>;
}

interface TableRow {
  key: string;
  name: string;
  brand: string | null;
  category: string | null;
  price: number | null;
  currency: string | null;
  productUrl: string | null;
  updatedAt: string | null;
}

function missingFields(row: TableRow): string[] {
  return [
    !row.brand ? "البراند" : null,
    !row.category ? "الفئة" : null,
    row.price === null ? "السعر" : null,
    !row.productUrl ? "رابط المنتج" : null,
  ].filter((field): field is string => field !== null);
}

export function ProductsView() {
  const { products } = useDemoData();
  const [query, setQuery] = useState("");
  const [missingOnly, setMissingOnly] = useState(false);
  const [preview, setPreview] = useState<PreviewResult | null>(null);
  const [importError, setImportError] = useState<string | null>(null);
  const [reading, setReading] = useState(false);

  const sourceRows = useMemo<TableRow[]>(
    () =>
      preview
        ? preview.products.map((product) => ({
            key: `preview-${product.id}`,
            name: product.name,
            brand: product.brand,
            category: product.category,
            price: product.price,
            currency: product.currency,
            productUrl: product.productUrl,
            updatedAt: product.updatedAt,
          }))
        : products.map((product) => ({
            key: `demo-${product.id}`,
            name: product.name,
            brand: product.brand,
            category: product.category,
            price: product.price,
            currency: product.currency,
            productUrl: product.productUrl,
            updatedAt: product.updatedAt,
          })),
    [preview, products],
  );

  const missingRows = useMemo(
    () =>
      sourceRows
        .map((row) => ({ row, fields: missingFields(row) }))
        .filter((entry) => entry.fields.length > 0),
    [sourceRows],
  );

  const rows = useMemo(() => {
    const term = query.trim().toLowerCase();

    return sourceRows.filter((row) => {
      if (missingOnly && missingFields(row).length === 0) {
        return false;
      }

      if (!term) {
        return true;
      }

      return `${row.name} ${row.brand ?? ""} ${row.category ?? ""}`
        .toLowerCase()
        .includes(term);
    });
  }, [sourceRows, query, missingOnly]);

  const notedPreviewRows = preview
    ? preview.products.filter((product) => product.notes.length > 0)
    : [];

  const resetPreview = () => {
    setPreview(null);
    setImportError(null);
    setQuery("");
    setMissingOnly(false);
  };

  return (
    <div className="h-full overflow-y-auto px-4 pb-20 pt-5 lg:px-6 lg:pb-6">
      <div className="mx-auto max-w-5xl">
        <header className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold">المنتجات</h1>
            <p className="mt-0.5 text-[13px] text-muted">
              البيانات الناقصة بتفضل فاضية وبيقولها الـ AI صراحة. مفيش تخمين.
            </p>
          </div>
          <span className="rounded-full bg-warn-bg px-2.5 py-0.5 text-[11px] text-warn">
            {preview ? "معاينة ملف — مش محفوظة" : "بيانات تجريبية"}
          </span>
        </header>

        <div className="mt-4 flex flex-wrap items-center gap-2">
          <div className="relative min-w-48 flex-1">
            <SearchIcon className="pointer-events-none absolute inset-y-0 start-2.5 my-auto size-4 text-muted" />
            <input
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="دوّر باسم المنتج أو البراند"
              aria-label="البحث في المنتجات"
              className="w-full rounded-lg border border-line bg-surface py-2 pe-3 ps-8 text-sm placeholder:text-muted"
            />
          </div>

          <button
            type="button"
            onClick={() => setMissingOnly((current) => !current)}
            aria-pressed={missingOnly}
            className={`rounded-full border px-3 py-1.5 text-[13px] transition-colors ${
              missingOnly
                ? "border-ink bg-ink text-bg"
                : "border-line bg-surface text-muted hover:bg-bg"
            }`}
          >
            فيها بيانات ناقصة ({missingRows.length})
          </button>

          <label
            className={`cursor-pointer rounded-lg border border-line bg-surface px-3 py-1.5 text-[13px] text-ink hover:bg-bg ${
              reading ? "pointer-events-none opacity-60" : ""
            }`}
          >
            {reading ? "بقرأ الملف…" : "اختيار ملف Excel"}
            <input
              type="file"
              accept=".xlsx"
              className="sr-only"
              disabled={reading}
              onChange={async (event) => {
                const file = event.target.files?.[0];
                event.target.value = "";

                if (!file) {
                  return;
                }

                setReading(true);
                setImportError(null);

                try {
                  const result = await readPreviewFile(file);
                  setPreview(result);
                  setQuery("");
                  setMissingOnly(false);
                } catch (error) {
                  setPreview(null);
                  setImportError(
                    error instanceof PreviewImportError
                      ? error.message
                      : "حصل خطأ غير متوقع أثناء قراءة الملف.",
                  );
                } finally {
                  setReading(false);
                }
              }}
            />
          </label>

          {preview && (
            <button
              type="button"
              onClick={resetPreview}
              className="rounded-lg border border-line px-3 py-1.5 text-[13px] text-muted hover:bg-bg"
            >
              مسح المعاينة
            </button>
          )}
        </div>

        {importError && (
          <div
            role="alert"
            className="mt-3 rounded-xl border border-bad bg-bad-bg px-3 py-2 text-[12px] leading-relaxed text-bad"
          >
            <b>تعذر قراءة الملف:</b> {importError}
          </div>
        )}

        {preview && (
          <div className="mt-3 rounded-xl border border-warn bg-warn-bg px-3 py-2.5 text-[12px] leading-relaxed text-warn">
            <b>معاينة مؤقتة لـ {preview.fileName}</b>
            <p className="mt-1">
              الملف اتقرأ <b>جوه المتصفح بس</b>: مفيش رفع للـ backend، مفيش حفظ،
              ومفيش قاعدة بيانات. البيانات اللي في الجدول تحت جاية من ملفك،
              وهتختفي أول ما تعمل refresh.
            </p>
            <p className="mt-1">
              الأعمدة اللي اتقريت: {preview.detectedColumns.join("، ")}
              {preview.missingColumns.length > 0 &&
                ` — مش موجودة في الملف: ${preview.missingColumns.join("، ")} (هتفضل «غير متاح»)`}
              .
            </p>
            {preview.truncated && (
              <p className="mt-1">
                الملف أكبر من الحد؛ اتعرض أول صفوف بس.
              </p>
            )}
          </div>
        )}

        <div className="mt-4 rounded-xl border border-line bg-surface p-4">
          <b className="text-sm">
            {preview
              ? "تقرير المعاينة"
              : "تقرير آخر استيراد (بيانات تجريبية)"}
          </b>
          <p className="mt-0.5 text-[11px] text-muted">
            {preview
              ? "تقرير مقروء من الملف في المتصفح. الاستيراد الفعلي (تحقق في الـ backend + حفظ) لسه المرحلة 1."
              : "التقرير ده مبني على بيانات العرض الحالية، مش على استيراد حقيقي."}
          </p>

          <div className="mt-2 text-[13px]">
            {preview
              ? `${preview.products.length} صف مقبول، ${preview.rejected.length} مرفوض، ${missingRows.length} فيها بيانات ناقصة`
              : `${products.length} صف: ${products.length - missingRows.length} اتحفظوا، ${missingRows.length} فيها ملاحظات`}
          </div>

          <ul className="mt-2 list-disc space-y-0.5 ps-5 text-[13px] text-muted">
            {preview
              ? [
                  ...preview.rejected
                    .slice(0, 5)
                    .map((entry) => (
                      <li key={`rejected-${entry.row}`}>
                        صف {entry.row}: {entry.reason}
                      </li>
                    )),
                  ...notedPreviewRows.slice(0, 5).map((product) => (
                    <li key={`noted-${product.id}`}>
                      {product.name}: {product.notes.join("، ")}
                    </li>
                  )),
                  preview.rejected.length > 5 && (
                    <li key="rejected-more">
                      و{preview.rejected.length - 5} صفوف مرفوضة تانية
                    </li>
                  ),
                  preview.rejected.length === 0 &&
                    notedPreviewRows.length === 0 && (
                      <li key="clean">كل الصفوف سليمة</li>
                    ),
                ]
              : [
                  ...missingRows.slice(0, 6).map((entry) => (
                    <li key={entry.row.key}>
                      {entry.row.name}: ناقص {entry.fields.join("، ")}
                    </li>
                  )),
                  missingRows.length > 6 && (
                    <li key="more">
                      و{missingRows.length - 6} صفوف تانية فيها نفس النوع
                    </li>
                  ),
                  missingRows.length === 0 && (
                    <li key="none">مفيش صفوف فيها ملاحظات</li>
                  ),
                ]}
          </ul>
        </div>

        <div className="mt-4 overflow-x-auto rounded-xl border border-line bg-surface">
          <table className="w-full min-w-[720px] text-start text-[13px]">
            <thead className="border-b border-line text-[12px] text-muted">
              <tr>
                <th className="px-3 py-2 text-start font-medium">المنتج</th>
                <th className="px-3 py-2 text-start font-medium">البراند</th>
                <th className="px-3 py-2 text-start font-medium">الفئة</th>
                <th className="px-3 py-2 text-start font-medium">السعر</th>
                <th className="px-3 py-2 text-start font-medium">رابط المنتج</th>
                <th className="px-3 py-2 text-start font-medium">
                  آخر تحديث
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 ? (
                <tr>
                  <td
                    colSpan={6}
                    className="px-3 py-10 text-center text-muted"
                  >
                    مفيش منتجات مطابقة
                  </td>
                </tr>
              ) : (
                rows.map((row) => (
                  <tr
                    key={row.key}
                    className="border-b border-line last:border-b-0"
                  >
                    <td className="px-3 py-2 font-medium">{row.name}</td>
                    <td className="px-3 py-2">{row.brand ?? <Missing />}</td>
                    <td className="px-3 py-2">
                      {row.category ?? <Missing />}
                    </td>
                    <td className="px-3 py-2 whitespace-nowrap">
                      {row.price === null ? (
                        <Missing />
                      ) : (
                        `${row.price.toLocaleString("en")}${row.currency ? ` ${row.currency}` : ""}`
                      )}
                    </td>
                    <td className="px-3 py-2">
                      {row.productUrl ? (
                        <a
                          href={`https://${row.productUrl}`}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="text-accent underline-offset-2 hover:underline"
                        >
                          فتح الرابط
                        </a>
                      ) : (
                        <Missing />
                      )}
                    </td>
                    <td className="px-3 py-2 whitespace-nowrap text-muted">
                      {row.updatedAt ?? <Missing />}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
