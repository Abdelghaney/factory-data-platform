"""Business rules for the NOOL training dataset."""
VERSION = '1.0'
DOMAINS = {
    'city': 'Cairo|Giza|Alexandria|Mansoura|Port Said|Assiut|Hurghada|Tanta|Ismailia|Beni Suef|Gharbia',
    'color': 'White|Black|Grey|Red|Navy',
    'size': 'S|M|L|XL|XXL',
    'unit': 'kg|piece|meter',
    'customer_type': 'Retail|Wholesale|Corporate|E-commerce',
    'movement_type': 'SALE|MAKE|OPEN',
    'status': 'DONE',
}
TRANSLATE = {
    'city': {'القاهرة':'Cairo','الجيزة':'Giza','الإسكندرية':'Alexandria','طنطا':'Tanta','المنصورة':'Mansoura'},
    'color': {'أبيض':'White','أسود':'Black','رمادي':'Grey','كحلي':'Navy'},
    'customer_type': {'جملة':'Wholesale','تجزئة':'Retail'},
}
OPTIONAL = {'customers':{'city'},'purchase_orders':{'source_order_id'},
            'purchase_lines':{'source_line_id'},'inventory_movements':{'reference_id'},
            'field_sales':{'legacy_order_id'}}
REFERENCES = {
    'customer_id':'customers','supplier_id':'suppliers','product_id':'products',
    'material_id':'materials','sales_order_id':'sales_orders','purchase_order_id':'purchase_orders'
}
INTEGERS = {'physical_qty','produced_qty','rejected_qty','qty','quantity','quantity_change'}
ZERO_OK = {'physical_qty','rejected_qty','vat_amount_egp'}
MONEY = {'standard_cost','selling_price','unit_cost_egp','unit_price_egp','price_egp',
         'line_total_egp','subtotal_egp','total_egp','vat_amount_egp'}

def norm(v):
    return ' '.join(v.split()).rstrip('.').casefold()

def aliases():
    for domain,values in DOMAINS.items():
        for v in values.split('|'):
            yield domain,norm(v),v,'ACTIVE'
        for v,target in TRANSLATE.get(domain,{}).items():
            yield domain,norm(v),target,'ACTIVE'

