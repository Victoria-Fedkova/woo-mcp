<?php
/**
 * Seeds WooCommerce with the demo catalog and orders exported by `python -m woo_mcp.demo`.
 * Run with: wp eval-file /dev-tools/seed.php /dev-tools/.cache/demo-data.json
 *
 * Orders are created through the WooCommerce CRUD classes (not the REST API),
 * because the REST API does not allow back-dating orders.
 */

if ( ! class_exists( 'WooCommerce' ) ) {
	WP_CLI::error( 'WooCommerce is not active.' );
}

// No order emails from a test store.
add_filter( 'pre_wp_mail', '__return_false' );
add_filter( 'woocommerce_email_enabled_new_order', '__return_false' );

$data = json_decode( file_get_contents( $args[0] ), true );
if ( ! $data ) {
	WP_CLI::error( 'Could not read seed data.' );
}

// Categories.
$cat_ids = array();
foreach ( $data['categories'] as $cat ) {
	$term = term_exists( $cat['slug'], 'product_cat' );
	if ( ! $term ) {
		$term = wp_insert_term( $cat['name'], 'product_cat', array( 'slug' => $cat['slug'] ) );
	}
	$cat_ids[ $cat['id'] ] = (int) $term['term_id'];
}

// Products. Demo IDs are mapped to the IDs WordPress assigns.
$product_ids   = array();
$variation_ids = array();
foreach ( $data['products'] as $p ) {
	$existing = wc_get_product_id_by_sku( $p['sku'] );
	if ( $existing ) {
		$product_ids[ $p['id'] ] = $existing;
		foreach ( $data['variations'][ (string) $p['id'] ] ?? array() as $v ) {
			$variation_ids[ $v['id'] ] = wc_get_product_id_by_sku( $v['sku'] );
		}
		continue;
	}
	$product = 'variable' === $p['type'] ? new WC_Product_Variable() : new WC_Product_Simple();
	$product->set_name( $p['name'] );
	$product->set_sku( $p['sku'] );
	$product->set_status( 'publish' );
	$product->set_short_description( $p['short_description'] );
	$product->set_category_ids( array_map( fn( $c ) => $cat_ids[ $c['id'] ], $p['categories'] ) );
	if ( 'simple' === $p['type'] ) {
		$product->set_regular_price( $p['regular_price'] );
		$product->set_manage_stock( (bool) $p['manage_stock'] );
		if ( $p['manage_stock'] ) {
			$product->set_stock_quantity( $p['stock_quantity'] );
			$product->set_low_stock_amount( $p['low_stock_amount'] );
		}
		$product->set_virtual( 'GIFT' === $p['sku'] );
	} else {
		$attribute = new WC_Product_Attribute();
		$attribute->set_name( $p['attributes'][0]['name'] );
		$attribute->set_options( $p['attributes'][0]['options'] );
		$attribute->set_visible( true );
		$attribute->set_variation( true );
		$product->set_attributes( array( $attribute ) );
	}
	$product_ids[ $p['id'] ] = $product->save();

	foreach ( $data['variations'][ (string) $p['id'] ] ?? array() as $v ) {
		$variation = new WC_Product_Variation();
		$variation->set_parent_id( $product_ids[ $p['id'] ] );
		$variation->set_sku( $v['sku'] );
		$variation->set_regular_price( $v['regular_price'] );
		$variation->set_manage_stock( true );
		$variation->set_stock_quantity( $v['stock_quantity'] );
		$variation->set_attributes( array( sanitize_title( $v['attributes'][0]['name'] ) => $v['attributes'][0]['option'] ) );
		$variation_ids[ $v['id'] ] = $variation->save();
	}
	if ( 'variable' === $p['type'] ) {
		WC_Product_Variable::sync( $product_ids[ $p['id'] ] );
	}
}
WP_CLI::log( sprintf( 'Products: %d', count( $product_ids ) ) );

// Orders.
$created = 0;
foreach ( $data['orders'] as $o ) {
	$order = wc_create_order( array( 'status' => 'pending' ) );
	foreach ( $o['line_items'] as $item ) {
		$pid     = $item['variation_id'] ? $variation_ids[ $item['variation_id'] ] : $product_ids[ $item['product_id'] ];
		$product = wc_get_product( $pid );
		$order->add_product( $product, $item['quantity'], array( 'total' => $item['total'], 'subtotal' => $item['total'] ) );
	}
	$order->set_address( $o['billing'], 'billing' );
	$order->set_address( $o['shipping'], 'shipping' );
	$shipping = new WC_Order_Item_Shipping();
	$shipping->set_method_title( $o['shipping_lines'][0]['method_title'] );
	$shipping->set_total( $o['shipping_total'] );
	$order->add_item( $shipping );
	$order->set_payment_method_title( $o['payment_method_title'] );
	$order->set_customer_note( $o['customer_note'] );
	$order->set_currency( $o['currency'] );
	$order->calculate_totals( false );
	$order->set_date_created( strtotime( $o['date_created'] ) );
	if ( $o['date_paid'] ) {
		$order->set_date_paid( strtotime( $o['date_paid'] ) );
	}
	if ( $o['date_completed'] ) {
		$order->set_date_completed( strtotime( $o['date_completed'] ) );
	}
	$order->set_status( $o['status'] );
	$order->save();
	foreach ( $o['refunds'] as $refund ) {
		wc_create_refund(
			array(
				'order_id'       => $order->get_id(),
				'amount'         => abs( (float) $refund['total'] ),
				'reason'         => $refund['reason'],
				'refund_payment' => false,
				'restock_items'  => false,
			)
		);
	}
	++$created;
}
// Completed and processing orders reduce stock: put the demo stock levels back.
foreach ( $data['products'] as $p ) {
	if ( $p['manage_stock'] ) {
		wc_update_product_stock( $product_ids[ $p['id'] ], $p['stock_quantity'] );
	}
	foreach ( $data['variations'][ (string) $p['id'] ] ?? array() as $v ) {
		wc_update_product_stock( $variation_ids[ $v['id'] ], $v['stock_quantity'] );
	}
}

WP_CLI::success( sprintf( 'Seeded %d products and %d orders.', count( $product_ids ), $created ) );
