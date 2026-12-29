"""One wording for paid links (owner 2026-12-29). Rules and sources: docs/PARTNERS.md, "Ad label".

"Affiliate link" or "Ad" alone is not enough in Germany; "Anzeige" is. The label stands at the top of the post.
"""
LABEL = '**Anzeige · Ad**'
PARTNER = f'{LABEL} · We earn a commission if you buy through our link. You pay nothing extra.'
# Amazon requires this exact sentence from its partners.
AMAZON = f'{LABEL} · As an Amazon Associate I earn from qualifying purchases.'
COUPONS = f'{LABEL} · We earn a commission if you buy through our links or switch your electricity contract.'
