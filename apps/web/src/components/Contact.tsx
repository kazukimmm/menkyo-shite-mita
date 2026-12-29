import type { Contact } from "../config";

/** 問い合わせ先。決まっていなければ何も出さない */
export function ContactLine({ contact }: { contact: Contact | null }) {
  if (!contact) return null;
  return (
    <p className="contact">
      問い合わせ先：<a href={contact.href}>{contact.text}</a>
    </p>
  );
}
