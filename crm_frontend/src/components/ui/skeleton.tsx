import { cn } from "@/lib/utils"

/*
  Skeletons, per DESIGN.md section 10.
  A skeleton mirrors the geometry it will become. No shimmer gradient: a
  single opacity pulse, 1.4s, staggered per row by the caller.
*/
function Skeleton({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="skeleton"
      aria-hidden
      className={cn("animate-skeleton rounded-xs bg-sunken", className)}
      {...props}
    />
  )
}

/* A row of text lines, used inside tables and feeds */
function SkeletonRow({ lines = 2, className }: { lines?: number; className?: string }) {
  return (
    <div className={cn("flex flex-col gap-1.5 px-4 py-3", className)}>
      {Array.from({ length: lines }).map((_, i) => (
        <Skeleton
          key={i}
          className={cn("h-2.5", i === 0 ? "w-1/2" : i === 1 ? "w-2/3" : "w-1/3")}
          style={{ animationDelay: `${i * 60}ms` }}
        />
      ))}
    </div>
  )
}

export { Skeleton, SkeletonRow }
