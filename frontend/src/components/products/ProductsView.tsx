"use client";

import { useMemo, useState } from "react";

import { SearchIcon } from "@/components/icons";
import { useDemoData } from "@/lib/demo-context";

function Missing() {
  return <span className="text-muted">غير متاح</span>;
}

export function ProductsView() {
  const { products } = useDemoData();
  const [query, setQuery] = useState("");
  const [missingOnly, setMissingOnly] = useState(false);
  const [importedFile, setImportedFile] = useState<string | null>(null);

  const missingRows = useMemo(
    () =>
      products
        .map((product) => ({
          id: product.id,
          name: product.name,
          fields: [
            !product.brand ? "البراند" : null,
            !product.category ? "الفئة" : null,
            product.price === null ? "السعر" : null,
            !product.productUrl ? "رابط المنتج" : null,
          ].filter((field): field is string => field !== null),
        }))
        .filter((row) => row.fields.length > 0),
    [products],
  );

  const missingCount = missingRows.length;

  const rows = useMemo(() => {
    const term = query.trim().toLowerCase();

    return products.filter((product) => {
      const missing =
        !product.brand ||
        !product.category ||
        product.price === null ||
        !product.productUrl;

      if (missingOnly && !missing) {
        return false;
      }

      if (!term) {
        return true;
      }

      return (
        product.name + (product.brand ?? "") + (product.category ?? "")
      )
        .toLowerCase()
        .includes(term);
    });
  }, [products, query, missingOnly]);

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
            بيانات تجريبية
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
            فيها بيانات ناقصة ({missingCount})
          </button>

          <label className="cursor-pointer rounded-lg border border-line bg-surface px-3 py-1.5 text-[13px] text-ink hover:bg-bg">
            اختيار ملف (معاينة)
            <input
              type="file"
              accept=".xlsx,.csv"
              className="sr-only"
              onChange={(event) => {
                const file = event.target.files?.[0];
                setImportedFile(file ? file.name : null);
              }}
            />
          </label>
        </div>

        <div className="mt-4 rounded-xl border border-line bg-surface p-4">
          <b className="text-sm">
            {importedFile
              ? `الملف المختار: ${importedFile}`
              : "تقرير آخر استيراد (بيانات تجريبية)"}
          </b>

          {importedFile && (
            <p className="mt-2 rounded-lg bg-warn-bg px-2.5 py-2 text-[12px] leading-relaxed text-warn">
              الملف ده <b>ما اتقراش</b> وما اتسجلش منه أي صف، والجدول تحت لسه
              بيعرض بيانات تجريبية. الاستيراد الفعلي (قراءة Excel، التحقق من
              الأعمدة، وإبلاغ الصفوف المرفوضة) جزء من المرحلة 1 في الـ SID ولسه
              ما اتبناش.
            </p>
          )}

          <p className="mt-0.5 text-[11px] text-muted">
            التقرير ده مبني على بيانات العرض الحالية، مش على استيراد حقيقي.
          </p>
          <div className="mt-2 text-[13px]">
            {products.length} صف: {products.length - missingCount} اتحفظوا،{" "}
            {missingCount} فيها ملاحظات
          </div>
          <ul className="mt-2 list-disc space-y-0.5 ps-5 text-[13px] text-muted">
            {missingRows.slice(0, 6).map((row) => (
              <li key={row.id}>
                {row.name}: ناقص {row.fields.join("، ")}
              </li>
            ))}
            {missingRows.length > 6 && (
              <li>و{missingRows.length - 6} صفوف تانية فيها نفس النوع</li>
            )}
            {missingRows.length === 0 && (
              <li>مفيش صفوف فيها ملاحظات</li>
            )}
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
                rows.map((product) => (
                  <tr
                    key={product.id}
                    className="border-b border-line last:border-b-0"
                  >
                    <td className="px-3 py-2 font-medium">{product.name}</td>
                    <td className="px-3 py-2">
                      {product.brand ?? <Missing />}
                    </td>
                    <td className="px-3 py-2">
                      {product.category ?? <Missing />}
                    </td>
                    <td className="px-3 py-2 whitespace-nowrap">
                      {product.price === null ? (
                        <Missing />
                      ) : (
                        `${product.price.toLocaleString("en")} جنيه`
                      )}
                    </td>
                    <td className="px-3 py-2">
                      {product.productUrl ? (
                        <a
                          href={`https://${product.productUrl}`}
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
                      {product.updatedAt}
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
