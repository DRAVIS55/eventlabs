from django.contrib import admin
from .models import Event, Ticket, TicketTransfer, Squad, SquadMembership, BotDetection

@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ['name', 'date', 'venue', 'total_tickets', 'price']
    search_fields = ['name', 'venue']

@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = ['id', 'event', 'owner', 'status', 'created_at']
    list_filter = ['status', 'event']
    search_fields = ['qr_code']

@admin.register(TicketTransfer)
class TicketTransferAdmin(admin.ModelAdmin):
    list_display = ['ticket', 'from_user', 'to_user', 'status', 'created_at']
    list_filter = ['status']

@admin.register(Squad)
class SquadAdmin(admin.ModelAdmin):
    list_display = ['name', 'event', 'created_at']

@admin.register(SquadMembership)
class SquadMembershipAdmin(admin.ModelAdmin):
    list_display = ['squad', 'user', 'joined_at']

@admin.register(BotDetection)
class BotDetectionAdmin(admin.ModelAdmin):
    list_display = ['ip_address', 'request_count', 'is_blocked', 'last_seen']
    list_filter = ['is_blocked']