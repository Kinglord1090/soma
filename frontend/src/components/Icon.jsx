export default function Icon({
  children,
  className = "",
  size = "sm"
}) {
  const sizeCls = size === "lg" ? "text-base" : size === "xs" ? "text-xs" : "text-sm";
  return <span className={`inline-flex items-center justify-center w-4 h-4 leading-none shrink-0 ${sizeCls} ${className}`}>
      {children}
    </span>;
}
