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

  const missingCount = products.filter(
    (product) =>
      !product.brand ||
      !product.category ||
      product.price === null ||
      !product.productUrl,
  ).length;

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

          <label className="cursor-pointer rounded-lg bg-accent px-3 py-1.5 text-[13px] text-accent-ink hover:opacity-90">
            استيراد ملف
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
              ? `تقرير استيراد: ${importedFile}`
              : "تقرير آخر استيراد"}
          </b>
          <p className="mt-0.5 text-[11px] text-muted">
            تقرير استعراضي — لن يتم استيراد أي ملف فعليًا في هذه النسخة
            التجريبية.
          </p>
          <div className="mt-2 text-[13px]">
            126 صف: 122 اتحفظوا، 4 فيها ملاحظات
          </div>
          <ul className="mt-2 list-disc space-y-0.5 ps-5 text-[13px] text-muted">
            <li>صف 18: السعر مش رقم</li>
            <li>صف 41: رابط المنتج غير صالح</li>
            <li>صف 77: اسم مكرر مع صف 52</li>
            <li>صف 103: العملة ناقصة</li>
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
