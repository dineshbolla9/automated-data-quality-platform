import Link from "next/link";

/** Verenta product lock-up: mark + parent brand + product name. */
export default function Brand({ href = "/", className = "brand" }: { href?: string; className?: string }) {
  return (
    <Link href={href} className={className} aria-label="Verenta Data Quality, home">
      {/* eslint-disable-next-line @next/next/no-img-element -- static 24px SVG, no optimisation needed */}
      <img src="/mark.svg" width={24} height={24} alt="" />
      <span><span className="parent">Verenta</span> Data Quality</span>
    </Link>
  );
}
