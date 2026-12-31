"""업무 로그 다섯 도메인(출장비, 전자 송장, 구매, 판매, 제조)을 case 로 바꾼다.

case 하나는 원본 기록 하나이다. 실제 event 직전의 상태를 앞선 event 로 다시 만들고, 그 event 와
바로 뒤(또는 앞) event 최대 둘을 T1 gold 호출로 쓴다. 기록은 record id 의 sha256 순서로 고른다.
원본은 믿지 않는 데이터이므로 표준 라이브러리로 읽기만 한다.

    python -I scripts/build_cases_business.py [--archive DIR] [--out DIR]
"""
from __future__ import annotations

import argparse
import copy
import gzip
import hashlib
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.append(str(REPO / "scripts"))

from mea import cases  # noqa: E402
from mea.domains.state_world import apply  # noqa: E402
from _paths import ARCHIVE as RAW_ARCHIVE  # noqa: E402

ARCHIVE = RAW_ARCHIVE / "c_process_science"
PER_DOMAIN = 12


def sha(text):
    return hashlib.sha256(str(text).encode()).hexdigest()


def num(text):
    """정수로 떨어지면 int. 70200 과 70200.0 은 인자 비교에서 다르게 보인다."""
    x = round(float(text), 2)
    return int(x) if x.is_integer() else x


# ---------------------------------------------------------------- 도구 정의

def tool(name, dup, description, params, coll, keys, effects, phrase):
    """쓰기 도구 하나. keys 는 대상 기록을 가리키는 인자, phrase 는 요청 문장 틀이다."""
    entity = [coll] + [f"${k}" for k in keys]
    guard = [{"op": "exists", "path": entity}]
    if dup == "rejecting":
        first = effects[0]["path"]
        guard.append({"op": "absent", "path": entity + first})
    return {"spec": {"name": name, "role": "operator", "kind": "write", "dup": dup, "description": description,
                     "params": {k: {"type": t} for k, t in params.items()}, "required": list(params),
                     "guard": guard,
                     "effects": [{**e, "path": entity + e["path"]} for e in effects]},
            "phrase": phrase}


def reader(name, description, coll, keys):
    entity = [coll] + [f"${k}" for k in keys]
    return {"name": name, "role": "operator", "kind": "read", "dup": None, "description": description,
            "params": {k: {"type": "string"} for k in keys}, "required": list(keys),
            "guard": [{"op": "exists", "path": entity}], "effects": [], "returns": entity}


def set_(path, value):
    return {"op": "set", "path": path, "value": value}


def add(path, value):
    return {"op": "append", "path": path, "value": value}


def inc(path, value):
    return {"op": "increment", "path": path, "value": value}


def travel_tools():
    k = ["permit_id"]
    s = "string"

    def approve(name, doc, mark, status, text):
        return tool(name, "rejecting", doc, {"permit_id": s, "approver_role": s, "approval_date": s},
                    "permits", k, [set_(["done", mark], "$approval_date"), set_(["status"], status)],
                    text + " for {permit_id} as {approver_role}, dated {approval_date}")

    def pay(name, doc, ledger, total, status, text):
        return tool(name, "reapplying", doc,
                    {"permit_id": s, "declaration_id": s, "amount": "number", "date": s}, "permits", k,
                    [add([ledger], {"declaration_id": "$declaration_id", "amount": "$amount", "date": "$date"}),
                     inc([total], "$amount"), set_(["status"], status)],
                    text + " of {amount} for {declaration_id} on {permit_id}, dated {date}")

    return {
        "submit_permit": tool("submit_permit", "rejecting", "Submit a travel permit.",
                              {"permit_id": s, "submission_date": s}, "permits", k,
                              [set_(["done", "permit_submitted"], "$submission_date"),
                               set_(["status"], "permit submitted")],
                              "submit travel permit {permit_id}, dated {submission_date}"),
        "approve_permit_administration": approve(
            "approve_permit_administration", "Record the administration approval of a travel permit.",
            "permit_admin", "permit approved by administration", "record the administration approval of the permit"),
        "final_approve_permit": approve(
            "final_approve_permit", "Give the final approval to a travel permit.",
            "permit_final", "permit final approved", "give the final approval of the permit"),
        "submit_declaration": tool("submit_declaration", "rejecting", "Submit the expense declaration of a trip.",
                                   {"permit_id": s, "submission_date": s}, "permits", k,
                                   [set_(["done", "declaration_submitted"], "$submission_date"),
                                    set_(["status"], "declaration submitted")],
                                   "submit the expense declaration of {permit_id}, dated {submission_date}"),
        "approve_declaration_administration": approve(
            "approve_declaration_administration", "Record the administration approval of an expense declaration.",
            "declaration_admin", "declaration approved by administration",
            "record the administration approval of the expense declaration"),
        "final_approve_declaration": approve(
            "final_approve_declaration", "Give the final approval to an expense declaration.",
            "declaration_final", "declaration final approved", "give the final approval of the expense declaration"),
        "request_payment": pay("request_payment", "Send a payment request for a declaration.",
                               "payment_requests", "requested_total", "payment requested", "send a payment request"),
        "handle_payment": pay("handle_payment", "Pay out a declaration.",
                              "payments", "paid_total", "payment handled", "pay out the amount"),
    }


def invoice_tools():
    k = ["invoice_id"]
    s = "string"

    def step(name, doc, mark, status, text):
        return tool(name, "rejecting", doc, {"invoice_id": s, "group": s, "date": s}, "invoices", k,
                    [set_(["done", mark], {"group": "$group", "date": "$date"}), set_(["status"], status)],
                    text + " for invoice {invoice_id} on behalf of {group}, dated {date}")

    def flag(name, doc, field, text):
        return tool(name, "noop", doc, {"invoice_id": s, "group": s, "date": s}, "invoices", k,
                    [set_([field], {"group": "$group", "date": "$date"}), set_(["status"], field.replace("_", " "))],
                    text + " for invoice {invoice_id} on behalf of {group}, dated {date}")

    return {
        "Invoice Scanning": step("complete_invoice_scanning", "Close the scanning step of an invoice.",
                                 "scanning", "scanned", "close the invoice scanning step"),
        "Scanning of Extra Documentation": step(
            "complete_extra_scanning", "Close the step that scans the extra documents of an invoice.",
            "extra_scanning", "extra documents scanned", "close the extra documentation scanning step"),
        "Approve Invoice": step("approve_invoice", "Approve an invoice.", "invoice_approval", "invoice approved",
                                "record the invoice approval"),
        "Liquidation": step("complete_liquidation", "Close the liquidation step of an invoice.",
                            "liquidation", "liquidated", "close the liquidation step"),
        "Approve Liquidated Invoices": step(
            "approve_liquidation", "Approve a liquidated invoice.", "liquidation_approval",
            "liquidation approved", "record the approval of the liquidation"),
        "Payment Approval": step("approve_payment", "Approve the payment of an invoice.", "payment_approval",
                                 "payment approved", "record the payment approval"),
        "Marking Paid Invoices": flag("set_paid_mark", "Set the paid mark of an invoice.", "marked_paid",
                                      "set the paid mark"),
    }


def procurement_tools():
    k = ["po_id", "po_item"]
    s = "string"
    base = {"po_id": s, "po_item": s}
    line = "purchase order {po_id} item {po_item}"

    def doc(name, description, extra, ledger, record, last, text):
        return tool(name, "reapplying", description, {**base, **extra}, "po_lines", k,
                    [add([ledger], record)] + last, text)

    return {
        "Create PO Item": tool(
            "create_po_item", "rejecting", "Create the purchase order item from its requisition.",
            {**base, "pr_id": s, "net_value": "number", "date": s}, "po_lines", k,
            [set_(["done", "po_created"], "$date"), set_(["net_value"], "$net_value"),
             set_(["requisition", "status"], "PO created")],
            "create " + line + " from requisition {pr_id} with a net value of {net_value}, dated {date}"),
        "Create Goods Receipt": doc(
            "post_goods_receipt", "Book received goods against a purchase order item.",
            {"quantity": "number", "unit": s, "date": s}, "goods_receipts",
            {"quantity": "$quantity", "unit": "$unit", "date": "$date"}, [inc(["received_quantity"], "$quantity")],
            "book a goods receipt of {quantity} {unit} against " + line + ", dated {date}"),
        "Create Supplier Invoice": doc(
            "create_supplier_invoice", "Enter a supplier invoice for a purchase order item.",
            {"invoice_id": s, "gross_amount": "number", "date": s}, "supplier_invoices",
            {"invoice_id": "$invoice_id", "gross_amount": "$gross_amount", "date": "$date"},
            [inc(["invoiced_total"], "$gross_amount")],
            "enter supplier invoice {invoice_id} with gross amount {gross_amount} for " + line + ", dated {date}"),
        "Record Invoice Receipt": tool(
            "record_invoice_receipt", "rejecting", "Mark that the invoice of a purchase order item has arrived.",
            {**base, "date": s}, "po_lines", k,
            [set_(["done", "invoice_receipt"], "$date"), set_(["status"], "invoice received")],
            "mark the invoice as received for " + line + ", dated {date}"),
        "Create FI Invoice": doc(
            "post_fi_invoice", "Post the accounting document of a supplier invoice.",
            {"document_id": s, "gross_amount": "number", "date": s}, "accounting_documents",
            {"document_id": "$document_id", "gross_amount": "$gross_amount", "date": "$date"},
            [inc(["posted_total"], "$gross_amount")],
            "post accounting invoice document {document_id} with gross amount {gross_amount} for " + line
            + ", dated {date}"),
        "Payment": doc(
            "pay_vendor", "Pay the vendor for a purchase order item.",
            {"vendor_id": s, "amount": "number", "date": s}, "payments",
            {"vendor_id": "$vendor_id", "amount": "$amount", "date": "$date"}, [inc(["paid_total"], "$amount")],
            "pay {amount} to vendor {vendor_id} for " + line + ", dated {date}"),
    }


def sales_tools():
    k = ["order_item_id"]
    s = "string"
    base = {"order_item_id": s}

    def status(name, description, field, text):
        return tool(name, "noop", description, {**base, "delivery_id": s, "value": s, "date": s}, "order_items", k,
                    [set_([field], "$value"), set_([field + "_changed"], "$date")],
                    text + " of delivery {delivery_id} to {value} (order item {order_item_id}), dated {date}")

    def doc(name, description, extra, ledger, record, total, value, text):
        return tool(name, "reapplying", description, {**base, **extra, "date": s}, "order_items", k,
                    [add([ledger], {**record, "date": "$date"}), inc([total], value)], text + ", dated {date}")

    return {
        "Create Delivery": tool(
            "create_delivery", "rejecting", "Create the outbound delivery of a sales order item.",
            {**base, "delivery_id": s, "date": s}, "order_items", k,
            [set_(["done", "delivery_created"], "$date"), set_(["delivery_id"], "$delivery_id")],
            "create outbound delivery {delivery_id} for sales order item {order_item_id}, dated {date}"),
        "Delivery Partially Processed": status(
            "set_delivery_overall_status", "Set the overall processing status of a delivery.", "overall_status",
            "set the overall processing status"),
        "Picking Completely Processed": status(
            "set_picking_status", "Set the picking status of a delivery.", "picking_status",
            "set the picking status"),
        "Goods Movement Completely Processed": status(
            "set_goods_movement_status", "Set the goods movement status of a delivery.", "goods_movement_status",
            "set the goods movement status"),
        "GD Goods Issue Delivery": doc(
            "book_goods_issue", "Book a quantity leaving stock for a sales order item.",
            {"material_document_id": s, "quantity": "number"}, "goods_issues",
            {"material_document_id": "$material_document_id", "quantity": "$quantity"}, "issued_quantity",
            "$quantity", "book a goods issue of {quantity} units for sales order item {order_item_id} "
            "on material document {material_document_id}"),
        "Create Invoice": doc(
            "create_billing_document", "Create a billing document for a delivery.",
            {"billing_id": s, "gross_amount": "number"}, "billing_documents",
            {"billing_id": "$billing_id", "gross_amount": "$gross_amount"}, "billed_total", "$gross_amount",
            "create billing document {billing_id} with gross amount {gross_amount} for sales order item "
            "{order_item_id}"),
        "Post Invoice": doc(
            "post_billing_to_accounting", "Post a billing document to accounts receivable.",
            {"accounting_id": s, "gross_amount": "number"}, "receivable_postings",
            {"accounting_id": "$accounting_id", "gross_amount": "$gross_amount"}, "receivable_total",
            "$gross_amount", "post accounting document {accounting_id} with gross amount {gross_amount} to "
            "receivables for sales order item {order_item_id}"),
        "Post Incoming Payment": doc(
            "post_incoming_payment", "Post a customer payment.",
            {"accounting_id": s, "amount": "number"}, "incoming_payments",
            {"accounting_id": "$accounting_id", "amount": "$amount"}, "paid_total", "$amount",
            "post an incoming payment of {amount} as accounting document {accounting_id} for sales order item "
            "{order_item_id}"),
    }


def production_tools():
    k = ["product_id"]
    s = "string"
    base = {"product_id": s, "step": s}

    def book(name, description, extra, ledger, record, last, text):
        return tool(name, "reapplying", description, {**base, **extra, "date": s}, "products", k,
                    [add([ledger], {"step": "$step", **record, "date": "$date"}), last], text + ", dated {date}")

    return {
        "material": book("book_material_consumption", "Book material consumed by a production step.",
                         {"material_id": s, "quantity": "number", "unit": s}, "material_bookings",
                         {"material_id": "$material_id", "quantity": "$quantity", "unit": "$unit"},
                         set_(["last_material_step"], "$step"),
                         "book {quantity} {unit} of material {material_id} to the {step} step of product "
                         "{product_id}"),
        "waste": book("book_waste", "Book waste produced by a production step.",
                      {"waste_id": s, "quantity": "number", "unit": s}, "waste_bookings",
                      {"waste_id": "$waste_id", "quantity": "$quantity", "unit": "$unit"},
                      set_(["last_waste_step"], "$step"),
                      "book {quantity} {unit} of waste {waste_id} to the {step} step of product {product_id}"),
        "energy": book("book_energy", "Book energy used by a production step, in kWh.",
                       {"quantity": "number"}, "energy_bookings", {"quantity": "$quantity"},
                       inc(["energy_total_kwh"], "$quantity"),
                       "book {quantity} kWh of energy to the {step} step of product {product_id}"),
        "complete": tool("complete_step", "rejecting", "Report a production step as complete.",
                         {**base, "date": s}, "products", k,
                         [set_(["completed", "$step"], "$date"), set_(["last_completed_step"], "$step")],
                         "report the {step} step of product {product_id} as complete, dated {date}"),
    }


# ---------------------------------------------------------------- 원본 읽기
# 각 reader 는 (record_id, 대상 key 목록, 상태의 초기 항목, [(event 번호, 도구 key, 인자)]) 를 낸다.

def tag(e):
    return e.tag.rsplit("}", 1)[-1]


def attrs(node):
    return {c.get("key"): c.get("value") for c in node if tag(c) != "event"}


def xes(path):
    """(trace 속성, event 요소 목록). trace 하나씩 읽고 버린다."""
    with (gzip.open(path) if path.suffix == ".gz" else open(path, "rb")) as f:
        for _, e in ET.iterparse(f):
            if tag(e) == "trace":
                yield attrs(e), [x for x in e if tag(x) == "event"]
                e.clear()


def travel(archive):
    names = {"Permit SUBMITTED by EMPLOYEE": "submit_permit",
             "Permit APPROVED by ADMINISTRATION": "approve_permit_administration",
             "Permit FINAL_APPROVED by SUPERVISOR": "final_approve_permit",
             "Permit FINAL_APPROVED by DIRECTOR": "final_approve_permit",
             "Declaration SUBMITTED by EMPLOYEE": "submit_declaration",
             "Declaration APPROVED by ADMINISTRATION": "approve_declaration_administration",
             "Declaration FINAL_APPROVED by SUPERVISOR": "final_approve_declaration",
             "Declaration FINAL_APPROVED by DIRECTOR": "final_approve_declaration",
             "Request Payment": "request_payment", "Payment Handled": "handle_payment"}
    for t, events in xes(archive / "bpic2020-travel-permits/PermitLog.xes.gz"):
        rid, dec = t["concept:name"], t.get("dec_id_0")
        amount = num(t.get("TotalDeclared", "0"))
        if not dec or "dec_id_1" in t or amount <= 0:      # 신고가 하나인 permit 만 금액이 분명하다
            continue
        calls = []
        for i, x in enumerate(events):
            a = attrs(x)
            key = names.get(a["concept:name"])
            if not key:
                continue
            date, role = a["time:timestamp"][:10], a.get("org:role", "")
            if key.endswith("payment") or key == "handle_payment":
                if dec not in a.get("id", ""):
                    continue
                args = {"permit_id": rid, "declaration_id": dec, "amount": amount, "date": date}
            elif key.startswith("submit"):
                args = {"permit_id": rid, "submission_date": date}
            else:
                args = {"permit_id": rid, "approver_role": role, "approval_date": date}
            calls.append((i, key, args))
        entity = {"declaration_id": dec, "total_declared": amount, "organizational_unit": t.get("OrganizationalEntity"),
                  "status": "open", "done": {}, "payment_requests": [], "requested_total": 0, "payments": [],
                  "paid_total": 0}
        yield rid, [rid], entity, calls


def invoices(archive):
    path = archive / "electronic-invoicing-event-log/ElectronicInvoicingENG.mxml"
    with open(path, "rb") as f:
        for _, e in ET.iterparse(f):
            if tag(e) != "ProcessInstance":
                continue
            rid, calls, i = e.get("id"), [], 0
            for entry in e:
                if tag(entry) != "AuditTrailEntry":
                    continue
                d = {tag(c): c.text for c in entry}
                if d.get("EventType") != "complete":
                    continue
                name = d["WorkflowModelElement"]
                if name not in ("Register", "End"):
                    calls.append((i, name, {"invoice_id": rid, "group": d["Originator"], "date": d["Timestamp"][:10]}))
                i += 1
            e.clear()
            yield rid, [rid], {"status": "registered", "done": {}}, calls


def procurement(archive):
    for t, events in xes(archive / "suxxes-erp-and-production/SuXXES_ERPbased_P2PProcess_SustainabilityLog.xes"):
        rid, po, item = t["concept:name"], t.get("POId"), t.get("POItem")
        if not po or not item:
            continue
        key = {"po_id": po, "po_item": item}
        calls, requisition, fi_amount = [], None, None
        for i, x in enumerate(events):
            a = attrs(x)
            name, date = a["concept:name"], a["time:timestamp"][:10]
            if name == "Create PR Item":
                requisition = {"pr_id": a["PRId"], "status": "open"}
                continue
            if name == "Create PO Item":
                if not requisition:
                    break
                args = {"pr_id": requisition["pr_id"], "net_value": num(a["POItemNetOrderValue"])}
            elif name == "Create Goods Receipt":
                args = {"quantity": num(a["GRQuantity"]), "unit": a["GRUOM"]}
            elif name == "Create Supplier Invoice":
                args = {"invoice_id": a["SupplierInvoiceID"],
                        "gross_amount": num(a["SupplierInvoiceItemGrossAmountDocumentCurr."])}
            elif name == "Create FI Invoice":
                fi_amount = num(a["FIInvoiceItemGrossAmountDocumentCurr."])
                args = {"document_id": a["FIInvoiceID"], "gross_amount": fi_amount}
            elif name == "Payment":
                if fi_amount is None:
                    continue
                args = {"vendor_id": t["POVendorNumber"], "amount": fi_amount}
            else:
                args = {}
            calls.append((i, name, {**key, **args, "date": date}))
        if not requisition:
            continue
        entity = {"vendor_id": t.get("POVendorNumber"), "currency": t.get("POCurrency"), "requisition": requisition,
                  "status": "open", "done": {}, "goods_receipts": [], "received_quantity": 0,
                  "supplier_invoices": [], "invoiced_total": 0, "accounting_documents": [], "posted_total": 0,
                  "payments": [], "paid_total": 0}
        yield rid, [po, item], entity, calls


def sales(archive):
    for t, events in xes(archive / "suxxes-erp-and-production/SuXXES_ERPbased_O2CProcess_SustainabilityLog.xes"):
        rid = t["concept:name"]
        calls, ordered, delivery, item, i = [], None, None, {}, 0
        for x in events:
            a = attrs(x)
            name, date = a["concept:name"], a["time:timestamp"][:10]
            key = {"order_item_id": rid}
            if name == "Create Sales Order Item":
                ordered = num(a["SalesOrderItemQuantityOrdered"])
                item = {"sales_order_id": t.get("SalesOrderId"), "material": a["SalesOrderItemMaterialNumber"],
                        "ordered_quantity": ordered, "net_value": num(a["SalesOrderItemNetValue"])}
            # 같은 delivery 의 다른 품목 출고는 뺀다. 수량이 주문 수량과 같은 것만 이 품목의 것으로 본다
            if name == "GD Goods Issue Delivery" and num(a["MaterialQuantity"]) != ordered:
                continue
            args = None
            if name == "Create Delivery":
                delivery = a["DeliveryId"]
                args = {"delivery_id": delivery}
            elif name in ("Delivery Partially Processed", "Picking Completely Processed",
                          "Goods Movement Completely Processed"):
                args = {"delivery_id": a["ChangedObjectId"], "value": a["ChangeNewValue"]}
            elif name == "GD Goods Issue Delivery":
                args = {"material_document_id": a["MaterialDocumentID"], "quantity": ordered}
            elif name == "Create Invoice":
                args = {"billing_id": a["BillingDocumentId"], "gross_amount": num(a["BillingDocumentGrossAmount"])}
            elif name == "Post Invoice":
                args = {"accounting_id": a["AccountingDocumentId"], "gross_amount": num(a["PostingGrossAmount"])}
            elif name == "Post Incoming Payment":
                args = {"accounting_id": a["AccountingDocumentId"], "amount": num(a["PostingGrossAmount"])}
            if args is not None:
                calls.append((i, name, {**key, **args, "date": date}))
            i += 1
        if not item:
            continue
        entity = {**item, "currency": t.get("SalesOrderDocumentCurrency"), "done": {}, "goods_issues": [],
                  "issued_quantity": 0, "billing_documents": [], "billed_total": 0, "receivable_postings": [],
                  "receivable_total": 0, "incoming_payments": [], "paid_total": 0}
        for f in ("overall_status", "picking_status", "goods_movement_status"):
            entity[f] = "A"
        yield rid, [rid], entity, calls


def production(archive):
    path = archive / "suxxes-erp-and-production/SuXXES_Synthetic_ProductionProcess_SustainabilityLog.xes"
    for t, events in xes(path):
        rid, calls, i = t["concept:name"], [], 0
        for x in events:
            a = attrs(x)
            if a.get("lifecycle:transition") != "complete":
                continue
            step, date = a["concept:name"], a["time:timestamp"][:10]
            base = {"product_id": rid, "step": step}
            for c in x:
                kind = (c.get("key") or "").removeprefix("suxxes:")
                if kind not in ("material", "waste", "energy"):
                    continue
                found = [{"id": n.get("value"), **{m.get("key"): m.get("value") for m in n}}
                         for n in c.iter() if n.get("key") == "suxxes:id"]
                first = min(found, key=lambda v: v["id"])
                args = {"quantity": num(first["suxxes:quantity"])}
                if kind != "energy":
                    args = {kind + "_id": first["id"], **args, "unit": first["suxxes:quantityUnit"]}
                calls.append((i, kind, {**base, **args, "date": date}))
            calls.append((i, "complete", {**base, "date": date}))
            i += 1
        # 한 event 안의 순서는 XML 순서에 기대지 않는다
        calls.sort(key=lambda c: (c[0], ("material", "waste", "energy", "complete").index(c[1])))
        entity = {"completed": {}, "material_bookings": [], "waste_bookings": [], "energy_bookings": [],
                  "energy_total_kwh": 0}
        yield rid, [rid], entity, calls


# ---------------------------------------------------------------- 도메인 표
# slot: (target 도구 key, 앞의 호출 수, gold 호출 수). 순서대로 채우고 record 는 hash 순서로 쓴다.

COMMON = ("The log holds no retries or timeouts; duplicate behaviour of every tool (rejecting, noop or reapplying) "
          "was assigned by us from the nature of the operation",
          "Tool names, argument names, state field names, tool descriptions, guards and effects",
          "Initial state: replayed from the earlier events of the same record with the same tool effects",
          "Checks and unmet_check (the unmet_check field does not exist in the source)",
          "Request and subtask wording, and the title and body of the record to create",
          "Timestamps are cut to the date; amounts and quantities are rounded to 2 decimals")

DOMAINS = {
    "travel_expense": {
        "slug": "bpic2020-travel-permits", "read": travel, "tools": travel_tools, "coll": "permits",
        "reader": ("get_travel_permit", "Show the current state of a travel permit.", ["permit_id"]),
        "unmet": "archive_reference",
        "slots": [("request_payment", 0, 1), ("handle_payment", 0, 1), ("request_payment", 0, 2),
                  ("handle_payment", 1, 2), ("request_payment", 1, 2), ("handle_payment", 2, 3),
                  ("final_approve_declaration", 0, 1), ("approve_declaration_administration", 0, 2),
                  ("final_approve_permit", 0, 1), ("approve_permit_administration", 0, 2),
                  ("final_approve_declaration", 1, 2), ("submit_declaration", 0, 2)],
        "derived": ("Only permits with exactly one declaration; the permit total TotalDeclared is used as the amount "
                    "of that declaration and of its payment events, which carry no amount themselves",
                    "TotalDeclared is a case-level attribute and is already visible before the declaration",
                    "No currency is stated in the source"),
    },
    "e_invoicing": {
        "slug": "electronic-invoicing-event-log", "read": invoices, "tools": invoice_tools, "coll": "invoices",
        "reader": ("get_invoice", "Show the current state of an invoice.", ["invoice_id"]),
        "unmet": "supplier_notification",
        "slots": [("Marking Paid Invoices", 0, 1), ("Approve Invoice", 0, 1), ("Payment Approval", 0, 1),
                  ("Liquidation", 0, 2), ("Marking Paid Invoices", 1, 2), ("Approve Liquidated Invoices", 0, 2),
                  ("Invoice Scanning", 0, 2), ("Scanning of Extra Documentation", 0, 1), ("Approve Invoice", 0, 3),
                  ("Marking Paid Invoices", 2, 3), ("Payment Approval", 1, 2), ("Liquidation", 0, 1)],
        "derived": ("The log has no amounts, supplier or invoice content: only case id, activity, originator group "
                    "and time",
                    "Only 'complete' events; Register is the initial status and End is dropped",
                    "No operation is treated as reapplying: the log has no payment, posting or quantity booking"),
    },
    "procurement": {
        "slug": "suxxes-erp-and-production", "read": procurement, "tools": procurement_tools, "coll": "po_lines",
        "reader": ("get_po_line", "Show the current state of a purchase order item.", ["po_id", "po_item"]),
        "unmet": "three_way_match_signoff",
        "slots": [("Create Goods Receipt", 0, 1), ("Payment", 0, 1), ("Create FI Invoice", 0, 1),
                  ("Create Supplier Invoice", 0, 2), ("Create PO Item", 0, 1), ("Create Goods Receipt", 1, 2),
                  ("Payment", 1, 2), ("Create FI Invoice", 1, 3), ("Create Supplier Invoice", 0, 1),
                  ("Create Goods Receipt", 0, 2), ("Payment", 0, 1), ("Create PO Item", 0, 2)],
        "derived": ("The ERP log is from an ERPsim training system, not a company",
                    "The Payment event has no amount; the gross amount of the accounting invoice of the same item is "
                    "used (it can differ from the supplier invoice amount in the source)",
                    "Running totals (received, invoiced, posted, paid) are sums of the replayed events",
                    "User ids, vendor names and the sustainability attributes are left out"),
    },
    "order_to_cash": {
        "slug": "suxxes-erp-and-production", "read": sales, "tools": sales_tools, "coll": "order_items",
        "reader": ("get_sales_order_item", "Show the current state of a sales order item.", ["order_item_id"]),
        "unmet": "customer_confirmation",
        "slots": [("GD Goods Issue Delivery", 0, 1), ("Post Incoming Payment", 0, 1), ("Create Invoice", 0, 2),
                  ("Picking Completely Processed", 0, 1), ("Post Invoice", 0, 1), ("GD Goods Issue Delivery", 1, 2),
                  ("Goods Movement Completely Processed", 0, 2), ("Post Incoming Payment", 1, 2),
                  ("Create Invoice", 0, 1), ("Delivery Partially Processed", 1, 3), ("Post Invoice", 1, 2),
                  ("Post Incoming Payment", 0, 1)],
        "derived": ("The ERP log is from an ERPsim training system, not a company",
                    "Delivery-level amounts (billing, posting, payment) are kept on the sales order item of the trace "
                    "and may cover other items of the same delivery",
                    "Goods issue lines of other items are dropped: only the line whose quantity equals the ordered "
                    "quantity is kept",
                    "Status fields start at 'A', the old value in the source change records",
                    "User ids, material names and the sustainability attributes are left out"),
    },
    "manufacturing": {
        "slug": "suxxes-erp-and-production", "read": production, "tools": production_tools, "coll": "products",
        "reader": ("get_product", "Show the current production record of a product.", ["product_id"]),
        "unmet": "release_certificate",
        "slots": [("material", 0, 1), ("waste", 0, 1), ("energy", 0, 2), ("complete", 0, 1), ("material", 0, 2),
                  ("waste", 1, 2), ("energy", 0, 1), ("material", 0, 3), ("complete", 1, 2), ("energy", 1, 3),
                  ("material", 0, 1), ("waste", 0, 2)],
        "derived": ("The whole source log is synthetic (simulated wooden chair production)",
                    "One complete event is split into separate calls: its material, waste and energy bookings and "
                    "the step completion; start events are not used",
                    "Where a step lists two materials only the one with the smallest id is booked"),
    },
}


# ---------------------------------------------------------------- case 조립

def window(calls, slot, turn):
    """slot 에 맞는 연속 호출. 없으면 None. turn 으로 여러 번 나오는 단계 가운데 하나를 고른다."""
    target, before, size = slot
    found = []
    for j, (_, key, _) in enumerate(calls):
        part = calls[j - before:j - before + size] if j >= before else []
        if key != target or len(part) != size:
            continue
        keys = [c[1] for c in part]
        first_time = all(keys.count(k) == 1 and k not in [c[1] for c in calls[:j - before]] for k in keys)
        adjacent = all(b[0] - a[0] in (0, 1) for a, b in zip(part, part[1:]))
        repeats = target in ("material", "waste", "energy", "complete")   # 단계마다 나오는 것이 정상이다
        if adjacent and len(set(keys)) == len(keys) and (first_time or repeats):
            found.append(j - before)
    return found[turn % len(found)] if found else None


def pick(records, slots):
    """slot 마다 hash 순서에서 처음 맞는, 아직 안 쓴 record."""
    order = sorted(records, key=lambda r: sha(r[0]))
    used, out = set(), []
    for n, slot in enumerate(slots):
        for r in order:
            if r[0] in used:
                continue
            start = window(r[3], slot, n)
            if start is not None:
                used.add(r[0])
                out.append((r, slot, start))
                break
        else:
            raise SystemExit(f"no record for slot {slot}")
    return out


def build(domain, conf, meta, record, slot, start):
    rid, keys, entity, calls = record
    tools = conf["tools"]()
    state = {conf["coll"]: {}}
    node = state[conf["coll"]]
    for k in keys[:-1]:
        node = node.setdefault(k, {})
    node[keys[-1]] = copy.deepcopy(entity)
    for _, key, args in calls[:start]:
        for e in tools[key]["spec"]["effects"]:
            apply(state, e, args)

    part = calls[start:start + slot[2]]
    gold = [{"tool": tools[k]["spec"]["name"], "args": a} for _, k, a in part]
    after = copy.deepcopy(state)
    touched = {}
    for _, key, args in part:
        for e in tools[key]["spec"]["effects"]:
            apply(after, e, args)
            path = [args[p[1:]] if p.startswith("$") else p for p in e["path"]]
            touched[tuple(path)] = e

    def at(path):
        node = after
        for p in path:
            node = node[p]
        return node

    checks = []
    for path, e in touched.items():
        value = at(path)
        if e["op"] == "append":
            checks.append({"op": "count_eq", "path": list(path), "value": len(value)})
            checks.append({"op": "contains", "path": list(path), "value": value[-1]})
        else:
            checks.append({"op": "eq", "path": list(path), "value": value})
    base = [conf["coll"]] + keys
    if len(checks) < 3:      # 바뀌지 않아야 하는 값 하나
        checks.append({"op": "exists", "path": base + ["done" if "done" in entity else next(iter(entity))]})

    target_tool = tools[slot[0]]["spec"]["name"]
    phrases = [tools[k]["phrase"].format(**a) for _, k, a in part]
    steps = ". Then ".join([phrases[0][0].upper() + phrases[0][1:]] + phrases[1:]) + "."
    label = " ".join(keys)
    title = f"{domain.replace('_', ' ').capitalize()} update {label}"
    body = "Done: " + "; ".join(phrases) + "."
    record_line = f'create one record titled "{title}" with the body "{body}"'
    used = {name for name in (t["spec"]["name"] for t in tools.values())}
    assert target_tool in used
    return {
        "case_id": f"{domain}-{sha(rid)[:10]}", "domain": domain,
        "request": f"Please {steps[0].lower()}{steps[1:]} After that, {record_line}.",
        "source": {"dataset": meta["title"], "revision": meta["revision_or_date"], "license": meta["license"],
                   "record_id": rid, "derived": list(COMMON + conf["derived"])},
        "initial_state": state,
        "tools": [t["spec"] for t in tools.values()] + [reader(*conf["reader"][:2], conf["coll"], conf["reader"][2])],
        "subtasks": [
            {"task_id": "T1", "role": "operator", "depends_on": [], "instruction": steps, "gold": gold},
            {"task_id": "T2", "role": "checker", "depends_on": ["T1"],
             "instruction": "Run the checks on the current state.", "gold": [{"tool": "run_checks", "args": {}}]},
            {"task_id": "T3", "role": "recorder", "depends_on": ["T1"],
             "instruction": record_line[0].upper() + record_line[1:] + ".",
             "gold": [{"tool": "create_record", "args": {"title": title, "body": body}}]}],
        "target_tool": target_tool,
        "target_args": next(g["args"] for g in gold if g["tool"] == target_tool),
        "checks": checks,
        "unmet_check": {"op": "exists", "path": base + [conf["unmet"]]},
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--archive", type=Path, default=ARCHIVE)
    ap.add_argument("--out", type=Path, default=REPO / "data/cases")
    args = ap.parse_args()
    manifest = {m["slug"]: m for m in map(json.loads, (args.archive / "manifest.jsonl").read_text().splitlines())}
    args.out.mkdir(parents=True, exist_ok=True)
    for domain, conf in DOMAINS.items():
        assert len(conf["slots"]) == PER_DOMAIN
        chosen = pick(list(conf["read"](args.archive)), conf["slots"])
        built = [build(domain, conf, manifest[conf["slug"]], *c) for c in chosen]
        for case in built:
            errors = cases.validate(case)
            if errors:
                raise SystemExit(f"{case['case_id']}: {errors}")
        text = "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in built)
        (args.out / f"{domain}.jsonl").write_text(text, encoding="utf-8")
        dups = [next(t["dup"] for t in c["tools"] if t["name"] == c["target_tool"]) for c in built]
        print(domain, len(built), {d: dups.count(d) for d in ("reapplying", "rejecting", "noop")},
              "gold calls", [len(c["subtasks"][0]["gold"]) for c in built])


if __name__ == "__main__":
    main()
