/** Starter saved replies for staff. Edit freely before sending. */
export interface SavedReply {
  id: string;
  label: string;
  text: string;
}

export const SAVED_REPLIES: SavedReply[] = [
  {
    id: "greeting",
    label: "ترحيب ومتابعة",
    text: "أهلًا بيك {customer_name}، أنا موظف خدمة العملاء وهتابع معاك بنفسي. قولي إيه اللي محتاجه وأنا أساعدك خطوة بخطوة.",
  },
  {
    id: "shipping",
    label: "الشحن والتوصيل",
    text: "الشحن عادة بيكون من ٣ إلى ٤ أيام عمل بعد تأكيد الطلب مع خدمة العملاء. لو حابب أتأكدلك من حالة طلب محدد، ابعتلي رقم الطلب.",
  },
  {
    id: "payment",
    label: "طرق الدفع",
    text: "الدفع متاح عند الاستلام، وإنستا باي، وفودافون كاش حسب المتاح عند إتمام الطلب من الموقع.",
  },
  {
    id: "returns",
    label: "الاسترجاع والاستبدال",
    text: "لو حصلت أي مشكلة في المنتج، ابعتلنا صورة واضحة لحالته وهنراجع معاك الخطوة الجاية حسب سياسة الاسترجاع.",
  },
  {
    id: "order-check",
    label: "طلب متابعة طلب",
    text: "تمام، هراجع طلبك رقم {order_number} دلوقتي وأرجعلك بالتحديث. شكرًا على صبرك.",
  },
];
