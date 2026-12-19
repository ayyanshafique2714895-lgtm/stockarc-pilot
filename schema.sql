CREATE TABLE IF NOT EXISTS public.stockarc_records (
    owner text NOT NULL CHECK(length(owner)=64),
    field text NOT NULL CHECK(field IN ('name','sales','rules')),
    value bytea NOT NULL,
    PRIMARY KEY(owner,field)
);
REVOKE ALL ON public.stockarc_records FROM PUBLIC;
