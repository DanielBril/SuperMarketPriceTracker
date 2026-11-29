-- Lazy-cached product image URLs (Open Food Facts) on public.products.
-- NULL  = not yet checked
-- ''    = checked on Open Food Facts, no image found (frontend falls back to CDN / placeholder)
-- 'http...' = resolved Open Food Facts image URL
ALTER TABLE public.products
    ADD COLUMN IF NOT EXISTS image_url TEXT;
