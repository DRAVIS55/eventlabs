from django.urls import path
from . import views

urlpatterns = [
    # Main pages
    path('', views.index, name='index'),
    
    # Authentication
    path('api/login/', views.user_login, name='login'),
    path('api/logout/', views.user_logout, name='logout'),
    path('api/register/', views.user_register, name='register'),
    path('api/current-user/', views.get_current_user, name='current_user'),
    
    # Events
    path('api/events/', views.get_events, name='get_events'),
    
    # Tickets
    path('api/purchase-ticket/', views.purchase_ticket, name='purchase_ticket'),
    path('api/my-tickets/', views.get_my_tickets, name='my_tickets'),
    path('api/generate-ticket-qr/', views.generate_ticket_qr, name='generate_ticket_qr'),
    path('api/scan-ticket-qr/', views.scan_ticket_qr, name='scan_ticket_qr'),
    
    # QR Code endpoints
    path('api/ticket/<int:ticket_id>/qr-image/', views.generate_qr_image, name='qr_image'),
    path('api/ticket/<int:ticket_id>/qr-url/', views.get_qr_code_url, name='qr_url'),
    
    # Verification endpoints
    path('verify/<str:qr_code>/', views.verify_ticket_page, name='verify_ticket'),
    path('api/verify/<str:qr_code>/', views.submit_verification, name='submit_verification'),
    
    # Transfers
    path('api/transfer-ticket/', views.transfer_ticket, name='transfer_ticket'),
    path('api/accept-transfer/', views.accept_transfer, name='accept_transfer'),
    path('api/pending-transfers/', views.get_pending_transfers, name='pending_transfers'),
    
    # Squads
    path('api/create-squad/', views.create_squad, name='create_squad'),
    path('api/my-squads/', views.get_user_squads, name='my_squads'),
    path('api/squad/<int:squad_id>/tickets/', views.get_squad_tickets, name='squad_tickets'),
    
    # Sessions
    path('api/active-sessions/', views.get_active_sessions, name='active_sessions'),
    path('api/end-other-sessions/', views.end_other_sessions, name='end_other_sessions'),
]
 
from django.urls import path
from . import event_organizer as views

urlpatterns += [
    # Main dashboard
    path('dashboard/', views.organizer_dashboard, name='dashboard'),
    
    # Event management
    path('api/events/', views.get_organizer_events, name='get_events'),
    path('api/events/create/', views.create_event, name='create_event'),
    path('api/events/<int:event_id>/update/', views.update_event, name='update_event'),
    path('api/events/<int:event_id>/delete/', views.delete_event, name='delete_event'),
    path('api/events/<int:event_id>/cancel/', views.cancel_event, name='cancel_event'),
    
    # Ticket verification
    path('api/verify-ticket/', views.verify_ticket, name='verify_ticket'),
    path('api/mark-ticket-used/', views.mark_ticket_used, name='mark_ticket_used'),
    
    # Bulk upload
    path('api/events/upload/', views.bulk_upload_events, name='bulk_upload_events'),
    
    # Transfer management
    path('api/transfers/', views.get_all_transfers, name='get_all_transfers'),
    path('api/transfers/<int:transfer_id>/approve/', views.approve_transfer, name='approve_transfer'),
    path('api/transfers/<int:transfer_id>/reject/', views.reject_transfer, name='reject_transfer'),
    
    # Squad management
    path('api/squads/', views.get_all_squads, name='get_all_squads'),
    path('api/squads/<int:squad_id>/', views.get_squad_details, name='get_squad_details'),
    
    # Reports and stats
    path('api/reports/', views.get_reports, name='get_reports'),
    path('api/dashboard-stats/', views.get_dashboard_stats, name='dashboard_stats'),
    
    # Bot detection
    path('api/bot-detections/', views.get_bot_detections, name='bot_detections'),
    path('api/bot-detections/<int:detection_id>/block/', views.block_bot, name='block_bot'),
    
    # Export
    path('api/events/<int:event_id>/export/', views.export_event_data, name='export_event_data'),
]